package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import io.netty.buffer.ByteBuf;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.codec.ByteBufCodecs;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;
import net.minecraft.resources.Identifier;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.Items;
import net.neoforged.neoforge.network.handling.IPayloadContext;

/**
 * Recipe lookups answered by a server that has ModDecoder, for clients without a recipe viewer: the client asks
 * {@code moddecoder:recipes_req} (id, item, max) and the server answers {@code moddecoder:recipes} (id, the recipes as
 * JSON text) from its RecipeManager. Both are optional payloads, like {@code moddecoder:rules}.
 */
public final class RecipesPayloads {
    static final int MAX_JSON = 60_000;

    private RecipesPayloads() {}

    public record Request(int id, String item, int max) implements CustomPacketPayload {
        public static final Type<Request> TYPE =
                new Type<>(Identifier.fromNamespaceAndPath(ModDecoder.MODID, "recipes_req"));
        public static final StreamCodec<ByteBuf, Request> CODEC = StreamCodec.composite(
                ByteBufCodecs.VAR_INT, Request::id,
                ByteBufCodecs.stringUtf8(256), Request::item,
                ByteBufCodecs.VAR_INT, Request::max,
                Request::new);

        @Override
        public Type<Request> type() {
            return TYPE;
        }
    }

    /** {@code json}: {"recipes": [...]} or {"error": "..."}. */
    public record Reply(int id, String json) implements CustomPacketPayload {
        public static final Type<Reply> TYPE =
                new Type<>(Identifier.fromNamespaceAndPath(ModDecoder.MODID, "recipes"));
        public static final StreamCodec<ByteBuf, Reply> CODEC = StreamCodec.composite(
                ByteBufCodecs.VAR_INT, Reply::id,
                ByteBufCodecs.stringUtf8(MAX_JSON), Reply::json,
                Reply::new);

        @Override
        public Type<Reply> type() {
            return TYPE;
        }
    }

    /** Per player: each lookup scans every recipe on the server thread, so a client can't spam them. */
    private static final java.util.Map<java.util.UUID, double[]> BUCKETS = new java.util.concurrent.ConcurrentHashMap<>();
    /** A burst of up to 60 lookups (the app's "need" asks for a whole recipe tree at once), then 20 a second. */
    private static final double BURST = 60, PER_SECOND = 20;

    /** Token bucket per player: true when this lookup may run. Only touched on the server thread. */
    private static boolean allow(java.util.UUID player, long now) {
        double[] b = BUCKETS.computeIfAbsent(player, k -> new double[] {BURST, now});
        b[0] = Math.min(BURST, b[0] + (now - b[1]) / 1000.0 * PER_SECOND);
        b[1] = now;
        if (b[0] < 1) {
            return false;
        }
        b[0] -= 1;
        return true;
    }

    /** Server side, on the server thread. */
    static void onRequest(Request req, IPayloadContext context) {
        JsonObject o = new JsonObject();
        Identifier id = Identifier.tryParse(req.item());
        Item item = id == null ? null : BuiltInRegistries.ITEM.getOptional(id).orElse(null);
        long now = System.currentTimeMillis();
        if (context.player() != null && !allow(context.player().getUUID(), now)) {
            o.addProperty("error", "too many recipe lookups, try again");
        } else if (item == null || item == Items.AIR || !(context.player() instanceof ServerPlayer player)) {
            o.addProperty("error", "unknown item id");
        } else {
            try {
                JsonArray recipes = VanillaRecipes.recipesFor(player.level().getServer(), item,
                        Math.max(1, Math.min(10, req.max())));
                o.add("recipes", recipes);
                while (o.toString().length() > MAX_JSON - 100 && !recipes.isEmpty()) {
                    recipes.remove(recipes.size() - 1); // stay under the payload's string limit
                }
            } catch (RuntimeException e) {
                ModDecoder.LOGGER.warn("ModDecoder: recipe lookup for {} failed", req.item(), e);
                o.addProperty("error", "lookup failed: " + e);
            }
        }
        context.reply(new Reply(req.id(), o.toString()));
    }
}
