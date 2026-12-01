package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.Items;

/**
 * Answers {"type":"recipes_req","id":n,"item":"minecraft:piston"} (recipes that make it, from the installed
 * {@link RecipeSource}, i.e. JEI) and {"type":"recipes_req","id":n,"find":"words"} (item ids whose id or name has all
 * the words; works without JEI). Client thread only.
 */
public final class RecipeService {
    private static final int MAX_RECIPES = 10;
    private static final int MAX_FOUND = 15;

    private static volatile RecipeSource source;

    private RecipeService() {}

    /** Called by the JEI plugin (null when JEI's runtime goes away). */
    public static void setSource(RecipeSource s) {
        source = s;
        ModDecoder.LOGGER.info("ModDecoder: recipe source {}", s == null ? "none" : s.name());
        JsonObject caps = new JsonObject();
        caps.addProperty("type", "caps");
        caps.addProperty("recipes", sourceName());
        AppLink.INSTANCE.send(caps);
    }

    /** Opens the recipe viewer (JEI) on the recipes that make this item; false without one. */
    static boolean showRecipes(ItemStack stack) {
        RecipeSource s = source;
        return s != null && s.showRecipes(stack);
    }

    /** "JEI", or null without a recipe viewer. */
    static String sourceName() {
        RecipeSource s = source;
        return s == null ? null : s.name();
    }

    static JsonObject answer(JsonObject req) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "recipes");
        if (req.has("id")) {
            o.add("id", req.get("id"));
        }
        if (req.has("find")) {
            String q = req.get("find").getAsString();
            o.addProperty("find", q);
            o.add("items", find(q));
            return o;
        }
        String itemId = req.has("item") ? req.get("item").getAsString() : "";
        o.addProperty("item", itemId);
        Identifier id = Identifier.tryParse(itemId);
        Item item = id == null ? null : BuiltInRegistries.ITEM.getOptional(id).orElse(null);
        if (item == null || item == Items.AIR) {
            o.addProperty("error", "unknown item id");
            return o;
        }
        RecipeSource s = source;
        if (s == null) {
            o.addProperty("error", "no recipe viewer (JEI) loaded");
            return o;
        }
        o.addProperty("source", s.name());
        try {
            o.add("recipes", s.recipesFor(new ItemStack(item), MAX_RECIPES));
        } catch (RuntimeException e) {
            ModDecoder.LOGGER.warn("ModDecoder: recipe lookup for {} failed", itemId, e);
            o.addProperty("error", "lookup failed: " + e);
        }
        return o;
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
