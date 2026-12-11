package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import net.minecraft.core.Holder;
import net.minecraft.core.HolderSet;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.tags.TagKey;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;

/**
 * Builds the recipe JSON the app reads (the shape JEI's source makes): {"type", "category", "machines": [id],
 * "inputs": [{"ref", "count"}], "makes", "also": [{"ref", "count"}], "partial"?}. A ref is "#tag", "id", "a | b"
 * (alternatives) or "fluid id". Shared by the REI, RRV and vanilla sources; no client code, so the server uses it too.
 */
public final class RecipeJson {
    static final int MAX_ALTERNATIVES = 4;
    static final int MAX_MACHINES = 3;
    /** The type every source gives crafting-table recipes, so the app's "need" can expand them. */
    public static final String CRAFTING = "minecraft:crafting";

    private RecipeJson() {}

    /** One slot of a recipe: what goes in it and how many. */
    public record Slot(String ref, long count) {}

    public static String id(Item item) {
        return BuiltInRegistries.ITEM.getKey(item).toString();
    }

    /**
     * The ref for a slot that accepts any of {@code stacks}: the tag when one is given or exactly matches the set of
     * items (viewers like REI and RRV don't keep the tag), else the ids. Null for an empty slot.
     */
    public static Slot slot(List<ItemStack> stacks, Optional<TagKey<Item>> tag) {
        List<ItemStack> items = stacks.stream().filter(s -> !s.isEmpty()).toList();
        if (items.isEmpty()) {
            return null;
        }
        long count = items.getFirst().getCount();
        if (tag.isPresent()) {
            return new Slot("#" + tag.get().location(), count);
        }
        Set<String> ids = new LinkedHashSet<>();
        for (ItemStack s : items) {
            ids.add(id(s.getItem()));
        }
        if (ids.size() > 1) {
            String inferred = tagFor(items, ids);
            if (inferred != null) {
                return new Slot(inferred, count);
            }
        }
        List<String> shown = new ArrayList<>(ids).subList(0, Math.min(MAX_ALTERNATIVES, ids.size()));
        return new Slot(String.join(" | ", shown) + (ids.size() > MAX_ALTERNATIVES ? " | ..." : ""), count);
    }

    /** "#tag" for the tag whose items are exactly {@code ids} (common "c:" tags first), or null. */
    static String tagFor(List<ItemStack> items, Set<String> ids) {
        Holder<Item> first = items.getFirst().typeHolder();
        List<TagKey<Item>> candidates = first.tags()
                .sorted(Comparator.comparing((TagKey<Item> t) -> !t.location().getNamespace().equals("c"))
                        .thenComparing(t -> !t.location().getNamespace().equals("minecraft"))
                        .thenComparing(t -> t.location().toString()))
                .toList();
        for (TagKey<Item> tag : candidates) {
            Optional<HolderSet.Named<Item>> set = BuiltInRegistries.ITEM.get(tag);
            if (set.isEmpty() || set.get().size() != ids.size()) {
                continue;
            }
            Set<String> members = new HashSet<>();
            set.get().forEach(h -> members.add(id(h.value())));
            if (members.equals(ids)) {
                return "#" + tag.location();
            }
        }
        return null;
    }

    /**
     * One recipe. {@code outputs}: every output slot as (alternatives); the first one containing {@code target} gives
     * "makes", the rest go to "also". {@code partial}: the inputs are a best guess (a modded recipe type the source
     * can only read generically).
     */
    public static JsonObject recipe(String type, String category, List<String> machines, List<Slot> inputs,
                                    String target, List<List<ItemStack>> outputs, boolean partial) {
        JsonObject r = new JsonObject();
        r.addProperty("type", type);
        r.addProperty("category", category);
        JsonArray m = new JsonArray();
        machines.stream().distinct().limit(MAX_MACHINES).forEach(m::add);
        r.add("machines", m);
        Map<String, Long> merged = new LinkedHashMap<>();
        for (Slot s : inputs) {
            if (s != null) {
                merged.merge(s.ref(), s.count(), Long::sum);
            }
        }
        JsonArray in = new JsonArray();
        merged.forEach((k, v) -> in.add(entry(k, v)));
        r.add("inputs", in);
        long makes = 0;
        JsonArray also = new JsonArray();
        for (List<ItemStack> out : outputs) {
            Optional<ItemStack> hit = out.stream().filter(s -> !s.isEmpty() && id(s.getItem()).equals(target))
                    .findFirst();
            if (hit.isPresent() && makes == 0) {
                makes = hit.get().getCount();
            } else {
                Slot s = slot(out, Optional.empty());
                if (s != null) {
                    also.add(entry(s.ref(), s.count()));
                }
            }
        }
        r.addProperty("makes", Math.max(1, makes));
        if (!also.isEmpty()) {
            r.add("also", also);
        }
        if (partial) {
            r.addProperty("partial", true);
        }
        return r;
    }

    private static JsonObject entry(String ref, long count) {
        JsonObject x = new JsonObject();
        x.addProperty("ref", ref);
        x.addProperty("count", count);
        return x;
    }

    /** True when any of the stacks is {@code target}. */
    public static boolean makes(List<ItemStack> stacks, Item target) {
        return stacks.stream().anyMatch(s -> !s.isEmpty() && s.is(target));
    }
}
