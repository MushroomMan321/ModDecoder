package com.moddecoded.moddecoder;

import com.google.gson.JsonObject;
import com.mojang.blaze3d.platform.InputConstants;
import com.mojang.brigadier.arguments.StringArgumentType;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.function.Supplier;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.gui.screens.inventory.AbstractContainerScreen;
import net.minecraft.commands.Commands;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.ModContainer;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.config.ModConfig;
import net.neoforged.fml.event.config.ModConfigEvent;
import net.neoforged.fml.event.lifecycle.FMLClientSetupEvent;
import net.neoforged.neoforge.client.event.ClientPlayerNetworkEvent;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.event.RegisterClientCommandsEvent;
import net.neoforged.neoforge.client.event.RegisterGuiLayersEvent;
import net.neoforged.neoforge.client.event.RegisterKeyMappingsEvent;
import net.neoforged.neoforge.client.event.ScreenEvent;
import net.neoforged.neoforge.client.gui.ConfigurationScreen;
import net.neoforged.neoforge.client.gui.IConfigScreenFactory;
import net.neoforged.neoforge.client.gui.VanillaGuiLayers;
import net.neoforged.neoforge.client.network.event.RegisterClientPayloadHandlersEvent;
import net.neoforged.neoforge.network.registration.HandlerThread;
import net.neoforged.neoforge.client.settings.KeyConflictContext;
import net.neoforged.neoforge.common.NeoForge;

/**
 * The client half of ModDecoder: keys, HUD, screens and the link to the app.
 *
 * <p>{@code dist = Dist.CLIENT}: never loaded on a dedicated server. The common half (the headset item, the server
 * config and the rules payload) is {@link ModDecoder}.
 */
@Mod(value = ModDecoder.MODID, dist = Dist.CLIENT)
public final class ModDecoderClient {
    private static final String MODID = ModDecoder.MODID;

    static final KeyMapping.Category CATEGORY =
            new KeyMapping.Category(Identifier.fromNamespaceAndPath(MODID, "main"));

    // made in the register event; IN_GAME: only active while no screen (chat, menus) is open
    private static KeyMapping pushToTalk;
    private static KeyMapping dismiss;
    private static KeyMapping pin;
    private static KeyMapping history;
    private static KeyMapping askKey;
    private static KeyMapping thumbsUp;
    private static KeyMapping thumbsDown;
    private static KeyMapping toggleChecklist;

    private static boolean pttDown;
    private static boolean pttGated;
    private static String worldKey;
    private static Supplier<Screen> openNextTick;
    private static ModContainer container;
    private static volatile JsonObject lastRulesSent;

    public ModDecoderClient(IEventBus modBus, ModContainer container) {
        ModDecoderClient.container = container;
        container.registerConfig(ModConfig.Type.CLIENT, ModDecoderConfig.SPEC);
        container.registerExtensionPoint(IConfigScreenFactory.class, ConfigurationScreen::new);

        modBus.addListener(ModDecoderClient::onRegisterKeys);
        modBus.addListener(ModDecoderClient::onRegisterLayers);
        modBus.addListener(ModDecoderClient::onClientSetup);
        modBus.addListener(ModDecoderClient::onConfigReload);
        NeoForge.EVENT_BUS.addListener(ModDecoderClient::onClientTick);
        NeoForge.EVENT_BUS.addListener(ModDecoderClient::onRegisterCommands);
        NeoForge.EVENT_BUS.addListener(ModDecoderClient::onScreenRender);
        NeoForge.EVENT_BUS.addListener(ModDecoderClient::onScreenClick);
        NeoForge.EVENT_BUS.addListener(ModDecoderClient::onLoggingOut);
        modBus.addListener(ModDecoderClient::onRegisterPayloadHandlers);
    }

    // ---- the server's headset rules (see HeadsetRules)

    private static void onRegisterPayloadHandlers(RegisterClientPayloadHandlersEvent event) {
        // the server's recipe answers complete a waiting lookup: no need to wait for the client thread
        event.register(RecipesPayloads.Reply.TYPE, HandlerThread.NETWORK,
                (payload, context) -> VanillaRecipeSources.onReply(payload));
        event.register(RulesPayload.TYPE, (payload, context) -> {
            HeadsetRules.Client.set(payload.requireHeadset(), HeadsetRules.Slot.parse(payload.headsetSlot()));
            ModDecoder.LOGGER.info("ModDecoder: server rules: headset {}{}",
                    payload.requireHeadset() ? "required, " : "not required", payload.requireHeadset()
                            ? payload.headsetSlot() : "");
        });
    }

    private static void onLoggingOut(ClientPlayerNetworkEvent.LoggingOut event) {
        HeadsetRules.Client.reset(); // the next server may not have the mod: no headset needed there
    }

    /**
     * True when the server requires a headset and the player doesn't have one: shows the hint and returns true, so
     * the caller sends nothing to the app.
     */
    static boolean blockedByHeadset(Minecraft mc) {
        if (HeadsetRules.Client.allows(mc.player)) {
            return false;
        }
        String key = HeadsetRules.Client.slot() == HeadsetRules.Slot.HEAD
                ? "moddecoder.hint.wear_headset" : "moddecoder.hint.need_headset";
        AnswerBox.showHint(Component.translatable(key).getString(), 0xFFFFB86A);
        return true;
    }

    /** Tells the app the current rules when they or the player's headset change (the app shows them in /state). */
    private static void syncRules(Minecraft mc) {
        JsonObject o = HeadsetRules.Client.toJson(mc.player);
        if (!o.equals(lastRulesSent) && AppLink.INSTANCE.isConnected()) {
            lastRulesSent = o;
            JsonObject m = o.deepCopy();
            m.addProperty("type", "rules");
            AppLink.INSTANCE.send(m);
        }
    }

    static void resendRules() {
        lastRulesSent = null;
    }

    private static KeyMapping key(String name, int defaultKey) {
        return new KeyMapping("key.moddecoder." + name, KeyConflictContext.IN_GAME, InputConstants.Type.KEYSYM,
                defaultKey, CATEGORY);
    }

    private static void onRegisterKeys(RegisterKeyMappingsEvent event) {
        int none = InputConstants.UNKNOWN.getValue();
        pushToTalk = key("push_to_talk", InputConstants.KEY_HOME);
        dismiss = key("dismiss", none);
        pin = key("pin", none);
        history = key("history", none);
        askKey = key("ask", none);
        thumbsUp = key("thumbs_up", none);
        thumbsDown = key("thumbs_down", none);
        toggleChecklist = key("toggle_checklist", none);
        event.registerCategory(CATEGORY);
        for (KeyMapping k : List.of(pushToTalk, dismiss, pin, history, askKey, thumbsUp, thumbsDown, toggleChecklist)) {
            event.register(k);
        }
    }

    private static void onRegisterLayers(RegisterGuiLayersEvent event) {
        event.registerAbove(VanillaGuiLayers.CHAT, Identifier.fromNamespaceAndPath(MODID, "hud"), Hud::render);
    }

    private static void onClientSetup(FMLClientSetupEvent event) {
        event.enqueueWork(RecipeService::installViewers);
        AppLink.INSTANCE.start();
    }

    private static void onConfigReload(ModConfigEvent.Reloading event) {
        if (event.getConfig().getSpec() == ModDecoderConfig.SPEC) {
            if (!Objects.equals(AppLink.INSTANCE.connectedUrl(), ModDecoderConfig.appUrl())) {
                AppLink.INSTANCE.reconnect(); // the app URL changed
            }
            AppLink.INSTANCE.sendPrefs();
        }
    }

    private static void onRegisterCommands(RegisterClientCommandsEvent event) {
        event.getDispatcher().register(Commands.literal("moddecoder")
                .then(Commands.literal("ask").then(Commands.argument("question", StringArgumentType.greedyString())
                        .executes(c -> {
                            ask(StringArgumentType.getString(c, "question"));
                            return 1;
                        })))
                .then(Commands.literal("history").executes(c -> {
                    openNextTick = () -> new HistoryScreen(false);
                    return 1;
                }))
                .then(Commands.literal("notes").executes(c -> {
                    openNextTick = () -> new HistoryScreen(true);
                    return 1;
                }))
                .then(Commands.literal("config").executes(c -> {
                    openNextTick = () -> new ConfigurationScreen(container, null);
                    return 1;
                })));
    }

    /** A typed question (the ask box or /moddecoder ask). */
    static void ask(String text) {
        if (blockedByHeadset(Minecraft.getInstance())) {
            return;
        }
        if (!AppLink.INSTANCE.isConnected()) {
            AnswerBox.showNotConnectedHint();
            return;
        }
        AppLink.INSTANCE.sendSimple("ask", "text", text);
        AnswerBox.update("thinking", text, "", null, null);
    }

    static void rate(String qid, int value) {
        if (!AppLink.INSTANCE.isConnected()) {
            AnswerBox.showNotConnectedHint();
            return;
        }
        JsonObject o = new JsonObject();
        o.addProperty("type", "rate");
        if (qid != null) {
            o.addProperty("qid", qid);
        }
        o.addProperty("value", value);
        o.addProperty("source", "key");
        AppLink.INSTANCE.send(o);
        AnswerBox.showHint(value > 0 ? "ModDecoder: rated good" : "ModDecoder: rated wrong", 0xFF8FB8D8);
    }

    private static void onClientTick(ClientTickEvent.Post event) {
        Minecraft mc = Minecraft.getInstance();
        if (openNextTick != null) { // after a command: the chat screen has closed by now
            Supplier<Screen> s = openNextTick;
            openNextTick = null;
            mc.setScreen(s.get());
        }
        String key = WorldKey.key(mc);
        if (!Objects.equals(key, worldKey)) { // joined / left / switched worlds
            worldKey = key;
            NotesStore.load(key);
            if (key == null) {
                AnswerBox.hide();
            }
            AppLink.INSTANCE.sendWorld(mc);
        }
        InventoryWatcher.tick(mc);
        RecipeService.tick();
        syncRules(mc);
        if (pushToTalk == null) {
            return;
        }
        while (dismiss.consumeClick()) {
            AnswerBox.hide();
            AppLink.INSTANCE.sendSimple("dismiss", null, null);
        }
        while (pin.consumeClick()) {
            pinCurrent();
        }
        while (history.consumeClick()) {
            mc.setScreen(new HistoryScreen(false));
        }
        while (askKey.consumeClick()) {
            mc.setScreen(new AskScreen());
        }
        while (thumbsUp.consumeClick()) {
            rateCurrent(1);
        }
        while (thumbsDown.consumeClick()) {
            rateCurrent(-1);
        }
        while (toggleChecklist.consumeClick()) {
            ChecklistPanel.toggleCollapsed();
        }
        boolean down = mc.screen == null && pushToTalk.isDown();
        if (down == pttDown) {
            return;
        }
        pttDown = down;
        if (down && blockedByHeadset(mc)) {
            pttGated = true; // the matching release isn't sent either
            return;
        }
        if (!down && pttGated) {
            pttGated = false;
            return;
        }
        if (AppLink.INSTANCE.isConnected()) {
            if (down && ModDecoderConfig.get(ModDecoderConfig.SEND_WORLD_STATE)) {
                JsonObject state = StateSnapshot.build(mc); // what they're looking at, at the moment they ask
                state.addProperty("reason", "ptt");
                AppLink.INSTANCE.send(state);
            }
            AppLink.INSTANCE.sendPtt(down);
        } else if (down) {
            AnswerBox.showNotConnectedHint();
        }
    }

    private static void pinCurrent() {
        AnswerBox.State a = AnswerBox.lastAnswer();
        if (a == null) {
            AnswerBox.showHint("ModDecoder: no answer to pin yet", 0xFFB8B8B8);
            return;
        }
        if (AppLink.INSTANCE.isConnected()) { // the app pins it and sends Claude's two-line version
            JsonObject o = new JsonObject();
            o.addProperty("type", "pin");
            if (a.qid() != null) {
                o.addProperty("qid", a.qid());
            }
            o.addProperty("q", a.q());
            o.addProperty("a", a.a());
            AppLink.INSTANCE.send(o);
        } else {
            NotesStore.add(a.qid() != null ? a.qid() : "local-" + System.currentTimeMillis(), a.q(), a.a());
        }
        AnswerBox.hide();
    }

    private static void rateCurrent(int value) {
        AnswerBox.State a = AnswerBox.lastAnswer();
        rate(a != null ? a.qid() : null, value);
    }

    /** Over container screens (the mouse is free): the checklist on top, clickable; on our config screens: status. */
    private static void onScreenRender(ScreenEvent.Render.Post event) {
        Screen screen = event.getScreen();
        if (screen instanceof AbstractContainerScreen<?>) {
            ChecklistPanel.render(event.getGuiGraphics(), Minecraft.getInstance().font, new ArrayList<>());
        } else if (screen.getClass().getName().startsWith(ConfigurationScreen.class.getName())
                && screen.getTitle().getString().contains("ModDecoder")) {
            boolean up = AppLink.INSTANCE.isConnected();
            String text = (up ? "App: connected to " : "App: not connected, trying ") + ModDecoderConfig.appUrl();
            event.getGuiGraphics().text(Minecraft.getInstance().font, Component.literal(text), 6, 6,
                    up ? 0xFF7FBF7F : 0xFFFF9A6A, true); // top left: clear of the title and the buttons
        }
    }

    private static void onScreenClick(ScreenEvent.MouseButtonPressed.Pre event) {
        if (event.getScreen() instanceof AbstractContainerScreen<?>
                && ChecklistPanel.click(event.getMouseButtonEvent().x(), event.getMouseButtonEvent().y())) {
            event.setCanceled(true);
        }
    }
}
