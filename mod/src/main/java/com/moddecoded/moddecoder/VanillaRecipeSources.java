package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import net.minecraft.client.Minecraft;
import net.minecraft.client.server.IntegratedServer;
import net.minecraft.world.item.ItemStack;
import net.neoforged.neoforge.client.network.ClientPacketDistributor;

/**
 * The recipe sources used when no recipe viewer is installed (client only):
 * {@link #SINGLE_PLAYER} asks the integrated server's RecipeManager on the server thread, {@link #SERVER} asks a
 * server that has ModDecoder over the {@code moddecoder:recipes_req} payload.
 */
final class VanillaRecipeSources {
    private static final long TIMEOUT_SECONDS = 5;

    private VanillaRecipeSources() {}

    static final RecipeSource SINGLE_PLAYER = new RecipeSource() {
        @Override
        public JsonArray recipesFor(ItemStack stack, int max) {
            return recipesForAsync(stack, max).join();
        }

        @Override
        public CompletableFuture<JsonArray> recipesForAsync(ItemStack stack, int max) {
            IntegratedServer server = Minecraft.getInstance().getSingleplayerServer();
            if (server == null) {
                return CompletableFuture.failedFuture(new IllegalStateException("no single-player world"));
            }
            // the RecipeManager belongs to the server thread
            return server.submit(() -> VanillaRecipes.recipesFor(server, stack.getItem(), max))
                    .orTimeout(TIMEOUT_SECONDS, TimeUnit.SECONDS);
        }

        @Override
        public String name() {
            return VanillaRecipes.NAME;
        }
    };

    private static final AtomicInteger NEXT_ID = new AtomicInteger();
    private static final Map<Integer, CompletableFuture<JsonArray>> PENDING = new ConcurrentHashMap<>();

    static final RecipeSource SERVER = new RecipeSource() {
        @Override
        public JsonArray recipesFor(ItemStack stack, int max) {
            throw new UnsupportedOperationException("asks the server: use recipesForAsync");
        }

        @Override
        public CompletableFuture<JsonArray> recipesForAsync(ItemStack stack, int max) {
            int id = NEXT_ID.incrementAndGet();
            CompletableFuture<JsonArray> f = new CompletableFuture<>();
            PENDING.put(id, f);
            f.orTimeout(TIMEOUT_SECONDS, TimeUnit.SECONDS).whenComplete((r, e) -> PENDING.remove(id));
            ClientPacketDistributor.sendToServer(new RecipesPayloads.Request(id, RecipeJson.id(stack.getItem()), max));
            return f;
        }

        @Override
        public String name() {
            return VanillaRecipes.NAME + " (server)";
        }
    };

    /** The server's answer (any thread). */
    static void onReply(RecipesPayloads.Reply reply) {
        CompletableFuture<JsonArray> f = PENDING.remove(reply.id());
        if (f == null) {
            return; // timed out already
        }
        try {
            JsonElement e = JsonParser.parseString(reply.json());
            JsonObject o = e.getAsJsonObject();
            if (o.has("error")) {
                f.completeExceptionally(new IllegalStateException(o.get("error").getAsString()));
            } else {
                f.complete(o.getAsJsonArray("recipes"));
            }
        } catch (RuntimeException ex) {
            f.completeExceptionally(ex);
        }
    }
}
