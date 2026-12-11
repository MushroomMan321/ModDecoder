package com.moddecoded.moddecoder.rei;

import com.google.gson.JsonArray;
import dev.architectury.fluid.FluidStack;
import com.moddecoded.moddecoder.RecipeJson;
import com.moddecoded.moddecoder.RecipeSource;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import me.shedaniel.rei.api.client.registry.category.CategoryRegistry;
import me.shedaniel.rei.api.client.registry.display.DisplayCategory;
import me.shedaniel.rei.api.client.view.ViewSearchBuilder;
import me.shedaniel.rei.api.common.display.Display;
import me.shedaniel.rei.api.common.entry.EntryIngredient;
import me.shedaniel.rei.api.common.entry.EntryStack;
import me.shedaniel.rei.api.common.entry.type.VanillaEntryTypes;
import me.shedaniel.rei.api.common.util.EntryStacks;
import me.shedaniel.rei.impl.display.DisplaySpec;
import net.minecraft.resources.Identifier;
import net.minecraft.world.item.ItemStack;

/**
 * Recipes that make an item, read from REI: what its recipe screen shows for the item (every category, any mod's),
 * each display's input slots with counts, the output count and the category's workstations. REI doesn't keep the
 * tag of a slot, so a slot whose items are exactly one tag's is given as that tag ({@link RecipeJson#slot}).
 */
final class ReiRecipeSource implements RecipeSource {
    private static final int MAX_PER_CATEGORY = 3;

    @Override
    public String name() {
        return "REI";
    }

    @Override
    public boolean showRecipes(ItemStack stack) {
        return ViewSearchBuilder.builder().addRecipesFor(EntryStacks.of(stack)).open();
    }

    @Override
    public JsonArray recipesFor(ItemStack stack, int max) {
        String target = RecipeJson.id(stack.getItem());
        Map<DisplayCategory<?>, List<DisplaySpec>> map = ViewSearchBuilder.builder()
                .addRecipesFor(EntryStacks.of(stack)).buildMapInternal();
        JsonArray out = new JsonArray();
        for (Map.Entry<DisplayCategory<?>, List<DisplaySpec>> e : map.entrySet()) {
            DisplayCategory<?> category = e.getKey();
            Identifier catId = category.getCategoryIdentifier().getIdentifier();
            if (catId.getPath().contains("information") || catId.getPath().endsWith("/tag")) {
                continue; // info pages and tag listings ("what's in #minecraft:..."), not recipes
            }
            List<String> machines = new ArrayList<>();
            CategoryRegistry.getInstance().get(category.getCategoryIdentifier()).getWorkstations()
                    .forEach(ing -> items(ing).stream().findFirst().ifPresent(s -> machines.add(RecipeJson.id(s.getItem()))));
            int n = 0;
            for (DisplaySpec spec : e.getValue()) {
                if (out.size() >= max || n >= MAX_PER_CATEGORY) {
                    break;
                }
                Display d = spec.provideInternalDisplay();
                List<RecipeJson.Slot> inputs = new ArrayList<>();
                for (EntryIngredient ing : d.getInputEntries()) {
                    inputs.add(slot(ing));
                }
                List<List<ItemStack>> outputs = new ArrayList<>();
                for (EntryIngredient ing : d.getOutputEntries()) {
                    outputs.add(items(ing));
                }
                if (outputs.stream().noneMatch(o -> RecipeJson.makes(o, stack.getItem()))) {
                    continue;
                }
                out.add(RecipeJson.recipe(type(catId), category.getTitle().getString(), machines, inputs, target,
                        outputs, false));
                n++;
            }
        }
        return out;
    }

    /** REI's crafting category is "minecraft:plugins/crafting"; the app knows crafting as "minecraft:crafting". */
    private static String type(Identifier catId) {
        if (catId.getNamespace().equals("minecraft") && catId.getPath().endsWith("/crafting")) {
            return RecipeJson.CRAFTING;
        }
        return catId.toString();
    }

    private static List<ItemStack> items(EntryIngredient ing) {
        List<ItemStack> out = new ArrayList<>();
        for (EntryStack<?> s : ing) {
            if (s.getType() == VanillaEntryTypes.ITEM) {
                out.add(s.castValue());
            }
        }
        return out;
    }

    /** An input slot: items (a tag when they are exactly one), else a fluid as "fluid id". */
    private static RecipeJson.Slot slot(EntryIngredient ing) {
        List<ItemStack> items = items(ing);
        if (!items.isEmpty()) {
            return RecipeJson.slot(items, Optional.empty());
        }
        for (EntryStack<?> s : ing) {
            if (!s.isEmpty() && s.getType() == VanillaEntryTypes.FLUID) {
                FluidStack fluid = s.castValue();
                return new RecipeJson.Slot("fluid " + s.getIdentifier(), fluid.getAmount());
            }
        }
        return null;
    }
}
