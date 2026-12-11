package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.WebSocket;
import java.time.Duration;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import net.minecraft.SharedConstants;
import net.minecraft.client.Minecraft;
import net.neoforged.fml.ModList;
import net.neoforged.neoforgespi.language.IModInfo;

/**
 * WebSocket client to the ModDecoder app (java.net.http, nothing shaded). Connects in the background, retries
 * quietly every few seconds while the app isn't running, and never blocks the game thread.
 *
 * <p>Out: {"type":"hello","mc":...,"mods":[...]} on connect, {"type":"ptt","down":true|false} (a "state" snapshot is
 * sent just before every press), {"type":"inv",...} when the inventory changes.
 * In: {"type":"assist","state":"listening"|"thinking"|"answer"|"hide","q":...,"a":...};
 * requests answered on the client thread with the same "id": {"type":"state_req"} -> "state",
 * {"type":"recipes_req","item"|"find":...} -> "recipes", {"type":"tag_count","tag":...} -> "tag_count".
 * Other types are ignored.
 */
final class AppLink {
    static final AppLink INSTANCE = new AppLink();

    private final ScheduledExecutorService scheduler = Executors.newSingleThreadScheduledExecutor(r -> {
        Thread t = new Thread(r, "ModDecoder app link");
        t.setDaemon(true);
        return t;
    });
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    private volatile WebSocket socket;      // open connection, or null
    private volatile String url;            // the URL it is connected (or connecting) to
    private boolean connecting;             // guarded by this
    private boolean started;                // guarded by this
    private int failures;                   // guarded by this; only the first failure in a row is logged
    private CompletableFuture<WebSocket> sendChain = CompletableFuture.completedFuture(null); // guarded by this

    private final java.util.Map<Integer, java.util.function.Consumer<JsonObject>> historyCallbacks =
            new java.util.concurrent.ConcurrentHashMap<>();
    private final java.util.concurrent.atomic.AtomicInteger nextRid = new java.util.concurrent.atomic.AtomicInteger();

    private AppLink() {}

    /** Asks the app for this world's past questions; the callback runs on the client thread. */
    void requestHistory(java.util.function.Consumer<JsonObject> callback) {
        int rid = nextRid.incrementAndGet();
        historyCallbacks.put(rid, callback);
        JsonObject o = new JsonObject();
        o.addProperty("type", "history_req");
        o.addProperty("rid", rid);
        o.addProperty("limit", 50);
        send(o);
    }

    /** {"type": type, key: value}. */
    void sendSimple(String type, String key, String value) {
        JsonObject o = new JsonObject();
        o.addProperty("type", type);
        if (key != null) {
            o.addProperty(key, value);
        }
        send(o);
    }

    void sendWorld(Minecraft mc) {
        JsonObject o = WorldKey.json(mc);
        o.addProperty("type", "world");
        send(o);
    }

    void sendPrefs() {
        JsonObject o = prefs();
        o.addProperty("type", "prefs");
        send(o);
    }

    private static JsonObject prefs() {
        JsonObject o = new JsonObject();
        o.addProperty("screenshot", ModDecoderConfig.get(ModDecoderConfig.SEND_SCREENSHOT));
        o.addProperty("world_state", ModDecoderConfig.get(ModDecoderConfig.SEND_WORLD_STATE));
        return o;
    }

    synchronized void start() {
        if (started) {
            return;
        }
        started = true;
        scheduler.execute(this::tryConnect);
    }

    String connectedUrl() {
        return url;
    }

    boolean isConnected() {
        WebSocket ws = socket;
        return ws != null && !ws.isOutputClosed() && !ws.isInputClosed();
    }

    /** Drops the connection; the next attempt uses the (possibly changed) URL from the config. */
    void reconnect() {
        WebSocket ws = socket;
        if (ws != null) {
            ws.abort(); // abort() doesn't call the listener, so clean up here
            onClosed(ws);
        }
    }

    void sendPtt(boolean down) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "ptt");
        o.addProperty("down", down);
        send(o);
    }

    synchronized void send(JsonObject message) {
        WebSocket ws = socket;
        if (ws == null) {
            return;
        }
        String text = message.toString();
        // java.net.http allows one outstanding send at a time: chain them.
        sendChain = sendChain
                .handle((ok, err) -> null)
                .thenCompose(ignored -> ws.sendText(text, true))
                .exceptionally(err -> null);
    }

    private void tryConnect() {
        synchronized (this) {
            if (connecting || socket != null) {
                return;
            }
            connecting = true;
        }
        URI uri;
        try {
            url = ModDecoderConfig.appUrl();
            uri = URI.create(url);
        } catch (IllegalArgumentException e) {
            ModDecoder.LOGGER.warn("ModDecoder: bad appUrl in the config: {}", e.getMessage());
            connectFailed();
            return;
        }
        http.newWebSocketBuilder()
                .connectTimeout(Duration.ofSeconds(2))
                .buildAsync(uri, new Listener())
                .whenComplete((ws, err) -> {
                    if (err != null) {
                        connectFailed();
                    }
                });
    }

    private void connectFailed() {
        synchronized (this) {
            connecting = false;
            if (failures++ == 0) {
                ModDecoder.LOGGER.info("ModDecoder: app not reachable at {}; retrying quietly",
                        ModDecoderConfig.appUrl());
            }
        }
        scheduleRetry();
    }

    private void scheduleRetry() {
        scheduler.schedule(this::tryConnect, ModDecoderConfig.reconnectSeconds(), TimeUnit.SECONDS);
    }

    private void onOpened(WebSocket ws) {
        synchronized (this) {
            socket = ws;
            connecting = false;
            failures = 0;
            sendChain = CompletableFuture.completedFuture(null);
        }
        ModDecoder.LOGGER.info("ModDecoder: connected to the app at {}", ModDecoderConfig.appUrl());
        ModDecoderClient.resendRules(); // the app restarted: tell it the headset rules again
        Minecraft.getInstance().execute(() -> {
            JsonObject h = hello();
            h.add("world", WorldKey.json(Minecraft.getInstance())); // on the client thread: reads the level
            send(h);
            InventoryWatcher.requestSend();
        });
    }

    private void onClosed(WebSocket ws) {
        synchronized (this) {
            if (socket != ws) {
                return; // already handled (onError and onClose can both fire)
            }
            socket = null;
            connecting = false;
        }
        ModDecoder.LOGGER.info("ModDecoder: disconnected from the app");
        AnswerBox.hide();
        scheduleRetry();
    }

    private static JsonObject hello() {
        JsonObject o = new JsonObject();
        o.addProperty("type", "hello");
        o.addProperty("mc", SharedConstants.getCurrentVersion().name());
        JsonArray mods = new JsonArray();
        for (IModInfo info : ModList.get().getMods()) {
            mods.add(info.getDisplayName());
        }
        o.add("mods", mods);
        o.addProperty("recipes", RecipeService.sourceName());
        o.add("prefs", prefs());
        return o;
    }

    private static void handle(String text) {
        JsonObject o;
        try {
            JsonElement e = JsonParser.parseString(text);
            if (!e.isJsonObject()) {
                return;
            }
            o = e.getAsJsonObject();
        } catch (RuntimeException e) {
            ModDecoder.LOGGER.debug("ModDecoder: ignoring a message that isn't JSON", e);
            return;
        }
        final JsonObject req = o;
        switch (str(o, "type")) {
            case "assist" -> AnswerBox.update(str(o, "state"), str(o, "q"), str(o, "a"),
                    o.has("status") ? str(o, "status") : null, o.has("qid") ? str(o, "qid") : null);
            case "checklist" -> ChecklistPanel.update(o.has("data") && o.get("data").isJsonObject()
                    ? o.getAsJsonObject("data") : null);
            case "note" -> Minecraft.getInstance().execute(() -> {
                if ("add".equals(str(req, "action"))) {
                    NotesStore.add(str(req, "id"), str(req, "q"), str(req, "text"));
                } else if ("update".equals(str(req, "action"))) {
                    NotesStore.update(str(req, "id"), str(req, "text"));
                } else if ("remove".equals(str(req, "action"))) {
                    NotesStore.remove(str(req, "id"));
                }
            });
            case "history" -> {
                java.util.function.Consumer<JsonObject> cb = INSTANCE.historyCallbacks.remove(
                        req.has("rid") ? req.get("rid").getAsInt() : -1);
                if (cb != null) {
                    Minecraft.getInstance().execute(() -> cb.accept(req));
                }
            }
            case "state_req" -> onClient(mc -> {
                JsonObject state = StateSnapshot.build(mc);
                if (req.has("id")) {
                    state.add("id", req.get("id"));
                }
                return state;
            });
            case "recipes_req" -> Minecraft.getInstance().execute(() -> RecipeService.answer(req)
                    .whenComplete((reply, e) -> {
                        if (reply != null) {
                            INSTANCE.send(reply);
                        }
                    }));
            case "tag_count" -> onClient(mc -> InventoryWatcher.answerTagCount(mc, req));
            default -> { } // newer app: ignore what we don't know
        }
    }

    /** Builds a reply on the client thread (game state is only safe to read there) and sends it. */
    private static void onClient(java.util.function.Function<Minecraft, JsonObject> reply) {
        Minecraft mc = Minecraft.getInstance();
        mc.execute(() -> {
            try {
                INSTANCE.send(reply.apply(mc));
            } catch (RuntimeException e) {
                ModDecoder.LOGGER.warn("ModDecoder: answering the app failed", e);
            }
        });
    }

    private static String str(JsonObject o, String key) {
        JsonElement e = o.get(key);
        return e != null && e.isJsonPrimitive() ? e.getAsString() : "";
    }

    private final class Listener implements WebSocket.Listener {
        private final StringBuilder partial = new StringBuilder();

        @Override
        public void onOpen(WebSocket ws) {
            onOpened(ws);
            ws.request(1);
        }

        @Override
        public CompletionStage<?> onText(WebSocket ws, CharSequence data, boolean last) {
            partial.append(data);
            if (last) {
                String text = partial.toString();
                partial.setLength(0);
                handle(text);
            }
            ws.request(1);
            return null;
        }

        @Override
        public CompletionStage<?> onClose(WebSocket ws, int statusCode, String reason) {
            onClosed(ws);
            return null;
        }

        @Override
        public void onError(WebSocket ws, Throwable error) {
            ModDecoder.LOGGER.debug("ModDecoder: app connection error", error);
            onClosed(ws);
        }
    }
}
