package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.CompletableFuture;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ClientPacketListener;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;
import net.neoforged.fml.ModList;

/**
 * Answers {"type":"recipes_req","id":n,"item":"minecraft:piston"} (recipes that make it, from the current
 * {@link RecipeSource}) and {"type":"recipes_req","id":n,"find":"words"} (item ids whose id or name has all the
 * words; works without any source). Client thread only.
 *
 * <p>The source, first one present: JEI, REI, RRV (each installed by its own package when that mod is loaded), then
 * the game's own recipes: the integrated server's in single player, or a server that has ModDecoder. Otherwise none.
 */
public final class RecipeService {
    private static final int MAX_RECIPES = 10;
    private static final int MAX_FOUND = 15;

    private static volatile RecipeSource jei;
    private static volatile RecipeSource rei;
    private static volatile RecipeSource rrv;
    private static String lastName = "";

    private RecipeService() {}

    /** Called by the JEI plugin (null when JEI's runtime goes away). */
    public static void setSource(RecipeSource s) {
        jei = s;
        tick();
    }

    /** At client setup: REI and RRV, when they're installed. Their packages are only touched then. */
    static void installViewers() {
        if (ModList.get().isLoaded("roughlyenoughitems")) {
            rei = load("REI", com.moddecoded.moddecoder.rei.ReiSupport::create);
        }
        if (ModList.get().isLoaded("rrv")) {
            rrv = load("RRV", com.moddecoded.moddecoder.rrv.RrvSupport::create);
        }
    }

    private static RecipeSource load(String name, java.util.function.Supplier<RecipeSource> factory) {
        try {
            return factory.get();
        } catch (LinkageError | RuntimeException e) { // a viewer version whose API changed: carry on without it
            ModDecoder.LOGGER.warn("ModDecoder: can't use {} for recipes", name, e);
            return null;
        }
    }

    /** The source in use right now, or null. */
    static RecipeSource current() {
        RecipeSource s = jei != null ? jei : rei != null ? rei : rrv;
        if (s != null) {
            return s;
        }
        Minecraft mc = Minecraft.getInstance();
        if (mc.getSingleplayerServer() != null) {
            return VanillaRecipeSources.SINGLE_PLAYER;
        }
        ClientPacketListener conn = mc.getConnection();
        if (conn != null && conn.hasChannel(RecipesPayloads.Request.TYPE)) {
            return VanillaRecipeSources.SERVER;
        }
        return null;
    }

    /** Every client tick: when the source changes (a viewer loads, a world is joined or left), log and tell the app. */
    static void tick() {
        String name = sourceName();
        String now = name == null ? "" : name;
        if (!now.equals(lastName)) {
            lastName = now;
            ModDecoder.LOGGER.info("ModDecoder: recipe source {}", name == null ? "none" : name);
            JsonObject caps = new JsonObject();
            caps.addProperty("type", "caps");
            caps.addProperty("recipes", name);
            AppLink.INSTANCE.send(caps);
        }
    }

    /** Opens the recipe viewer on the recipes that make this item; false without one. */
    static boolean showRecipes(ItemStack stack) {
        RecipeSource s = current();
        return s != null && s.showRecipes(stack);
    }

    /** "JEI", "REI", "RRV", "vanilla", "vanilla (server)", or null without any. */
    static String sourceName() {
        RecipeSource s = current();
        return s == null ? null : s.name();
    }

    /** The answer to a recipes_req; completes on whatever thread the source finishes on. */
    static CompletableFuture<JsonObject> answer(JsonObject req) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "recipes");
        if (req.has("id")) {
            o.add("id", req.get("id"));
        }
        if (req.has("find")) {
            String q = req.get("find").getAsString();
            o.addProperty("find", q);
            o.add("items", find(q));
            return CompletableFuture.completedFuture(o);
        }
        String itemId = req.has("item") ? req.get("item").getAsString() : "";
        o.addProperty("item", itemId);
        if (Minecraft.getInstance().level == null) {
            // on the title screen item data isn't loaded yet (new ItemStack throws "Components not bound yet")
            o.addProperty("error", "not in a world yet: recipes can be looked up once a world is loaded");
            return CompletableFuture.completedFuture(o);
        }
        Identifier id = Identifier.tryParse(itemId);
        Item item = id == null ? null : BuiltInRegistries.ITEM.getOptional(id).orElse(null);
        if (item == null || item == Items.AIR) {
            o.addProperty("error", "unknown item id");
            return CompletableFuture.completedFuture(o);
        }
        RecipeSource s = current();
        if (s == null) {
            o.addProperty("error", "no recipe viewer (JEI, REI or RRV), and the server doesn't have ModDecoder");
            return CompletableFuture.completedFuture(o);
        }
        o.addProperty("source", s.name());
        CompletableFuture<JsonArray> f;
        try {
            f = s.recipesForAsync(new ItemStack(item), MAX_RECIPES);
        } catch (RuntimeException e) {
            f = CompletableFuture.failedFuture(e);
        }
        return f.handle((recipes, e) -> {
            if (e != null) {
                Throwable cause = e instanceof java.util.concurrent.CompletionException && e.getCause() != null
                        ? e.getCause() : e;
                ModDecoder.LOGGER.warn("ModDecoder: recipe lookup for {} from {} failed", itemId, s.name(), cause);
                o.addProperty("error", "lookup failed: " + cause);
            } else {
                o.add("recipes", recipes);
            }
            return o;
        });
    }

    private static JsonArray find(String query) {
        String[] words = query.toLowerCase(Locale.ROOT).trim().split("\\s+");
        record Hit(int rank, String id, String name) {}
        List<Hit> hits = new ArrayList<>();
        for (Item item : BuiltInRegistries.ITEM) {
            if (item == Items.AIR) {
                continue;
            }
            String id = BuiltInRegistries.ITEM.getKey(item).toString();
            String name = new ItemStack(item).getHoverName().getString();
            String hay = (id.replace('_', ' ') + " " + name).toLowerCase(Locale.ROOT);
            boolean all = true;
            for (String w : words) {
                if (!hay.contains(w)) {
                    all = false;
                    break;
                }
            }
            if (all) {
                boolean exact = name.equalsIgnoreCase(query.trim())
                        || id.substring(id.indexOf(':') + 1).replace('_', ' ').equalsIgnoreCase(query.trim());
                hits.add(new Hit((exact ? 0 : 1000) + id.length(), id, name));
            }
        }
        hits.sort((a, b) -> Integer.compare(a.rank(), b.rank()));
        JsonArray out = new JsonArray();
        for (Hit h : hits.subList(0, Math.min(MAX_FOUND, hits.size()))) {
            JsonObject o = new JsonObject();
            o.addProperty("id", h.id());
            o.addProperty("name", h.name());
            out.add(o);
        }
        return out;
    }
}
