package com.moddecoded.moddecoder.jei;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.moddecoded.moddecoder.RecipeSource;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import mezz.jei.api.constants.VanillaTypes;
import mezz.jei.api.gui.IRecipeLayoutDrawable;
import mezz.jei.api.gui.ingredient.IRecipeSlotView;
import mezz.jei.api.ingredients.IIngredientHelper;
import mezz.jei.api.ingredients.ITypedIngredient;
import mezz.jei.api.recipe.IFocus;
import mezz.jei.api.recipe.IFocusFactory;
import mezz.jei.api.recipe.IFocusGroup;
import mezz.jei.api.recipe.IRecipeManager;
import mezz.jei.api.recipe.RecipeIngredientRole;
import mezz.jei.api.recipe.category.IRecipeCategory;
import mezz.jei.api.runtime.IJeiRuntime;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.tags.TagKey;
import net.minecraft.world.item.ItemStack;

/**
 * Recipes that make an item, read from JEI the way its recipe screen shows them: every category that has the item
 * as an output, each recipe's slots (inputs with counts, a tag when JEI knows the slot's tag, else the alternatives),
 * the output count, and the category's crafting stations (machines). Works for any mod's categories.
 */
final class JeiRecipeSource implements RecipeSource {
    private static final int MAX_PER_CATEGORY = 3;
    private static final int MAX_ALTERNATIVES = 4;
    private static final int MAX_MACHINES = 3;

    private final IJeiRuntime runtime;

    JeiRecipeSource(IJeiRuntime runtime) {
        this.runtime = runtime;
    }

    @Override
    public String name() {
        return "JEI";
    }

    @Override
    public boolean showRecipes(ItemStack stack) {
        IFocusFactory ff = runtime.getJeiHelpers().getFocusFactory();
        runtime.getRecipesGui().show(ff.createFocus(RecipeIngredientRole.OUTPUT, VanillaTypes.ITEM_STACK, stack));
        return true;
    }

    @Override
    public JsonArray recipesFor(ItemStack stack, int max) {
        IRecipeManager rm = runtime.getRecipeManager();
        IFocusFactory ff = runtime.getJeiHelpers().getFocusFactory();
        IFocus<ItemStack> focus = ff.createFocus(RecipeIngredientRole.OUTPUT, VanillaTypes.ITEM_STACK, stack);
        IFocusGroup group = ff.createFocusGroup(List.of(focus));
        String target = BuiltInRegistries.ITEM.getKey(stack.getItem()).toString();
        JsonArray out = new JsonArray();
        List<IRecipeCategory<?>> categories = rm.createRecipeCategoryLookup().limitFocus(List.of(focus)).get().toList();
        for (IRecipeCategory<?> category : categories) {
            if (out.size() >= max) {
                break;
            }
            if (category.getRecipeType().getUid().toString().equals("jei:information")) {
                continue; // info pages, not recipes
            }
            addCategory(rm, category, focus, group, target, out, max);
        }
        return out;
    }

    private <T> void addCategory(IRecipeManager rm, IRecipeCategory<T> category, IFocus<ItemStack> focus,
                                 IFocusGroup group, String target, JsonArray out, int max) {
        List<String> machines = rm.createCraftingStationLookup(category.getRecipeType()).getItemStack()
                .limit(MAX_MACHINES).map(s -> BuiltInRegistries.ITEM.getKey(s.getItem()).toString()).toList();
        List<T> recipes = rm.createRecipeLookup(category.getRecipeType()).limitFocus(List.of(focus)).get()
                .limit(MAX_PER_CATEGORY).toList();
        for (T recipe : recipes) {
            if (out.size() >= max) {
                return;
            }
            Optional<IRecipeLayoutDrawable<T>> layout = rm.createRecipeLayoutDrawable(category, recipe, group);
            if (layout.isEmpty()) {
                continue;
            }
            JsonObject r = new JsonObject();
            r.addProperty("type", category.getRecipeType().getUid().toString());
            r.addProperty("category", category.getTitle().getString());
            JsonArray m = new JsonArray();
            machines.forEach(m::add);
            r.add("machines", m);
            Map<String, Long> inputs = new LinkedHashMap<>();
            JsonArray outputs = new JsonArray();
            long makes = 0;
            for (IRecipeSlotView slot : layout.get().getRecipeSlotsView().getSlotViews()) {
                if (slot.isEmpty()) {
                    continue;
                }
                if (slot.getRole() == RecipeIngredientRole.INPUT) {
                    Ref ref = ref(slot);
                    if (ref != null) {
                        inputs.merge(ref.ref, ref.amount, Long::sum);
                    }
                } else if (slot.getRole() == RecipeIngredientRole.OUTPUT) {
                    Ref ref = ref(slot);
                    if (ref == null) {
                        continue;
                    }
                    boolean isTarget = slot.getItemStacks().anyMatch(s ->
                            BuiltInRegistries.ITEM.getKey(s.getItem()).toString().equals(target));
                    if (isTarget && makes == 0) {
                        makes = slot.getItemStacks().filter(s ->
                                BuiltInRegistries.ITEM.getKey(s.getItem()).toString().equals(target))
                                .findFirst().map(ItemStack::getCount).orElse(1);
                    } else {
                        JsonObject x = new JsonObject();
                        x.addProperty("ref", ref.ref);
                        x.addProperty("count", ref.amount);
                        outputs.add(x);
                    }
                }
            }
            JsonArray in = new JsonArray();
            inputs.forEach((k, v) -> {
                JsonObject x = new JsonObject();
                x.addProperty("ref", k);
                x.addProperty("count", v);
                in.add(x);
            });
            r.add("inputs", in);
            r.addProperty("makes", Math.max(1, makes));
            if (!outputs.isEmpty()) {
                r.add("also", outputs);
            }
            out.add(r);
        }
    }

    private record Ref(String ref, long amount) {}

    /** "#tag" when JEI knows the slot's tag, else "id" or "a | b" (alternatives); fluids as "fluid id". */
    private Ref ref(IRecipeSlotView slot) {
        Optional<ITypedIngredient<?>> shown = slot.getDisplayedIngredient();
        long amount = shown.map(this::amount).orElse(1L);
        Optional<TagKey<?>> tag = slot.getTagKey();
        if (tag.isPresent()) {
            return new Ref("#" + tag.get().location(), amount);
        }
        Set<String> ids = new LinkedHashSet<>();
        List<ITypedIngredient<?>> all = new ArrayList<>(slot.getAllIngredients().toList());
        for (ITypedIngredient<?> i : all) {
            String id = id(i);
            if (id != null) {
                ids.add(id);
            }
            if (ids.size() >= MAX_ALTERNATIVES) {
                break;
            }
        }
        if (ids.isEmpty()) {
            return null;
        }
        String ref = String.join(" | ", ids) + (all.size() > ids.size() && ids.size() >= MAX_ALTERNATIVES ? " | ..." : "");
        return new Ref(ref, amount);
    }

    private String id(ITypedIngredient<?> ingredient) {
        Optional<ItemStack> stack = ingredient.getItemStack();
        if (stack.isPresent()) {
            return BuiltInRegistries.ITEM.getKey(stack.get().getItem()).toString();
        }
        return otherId(ingredient.getIngredient());
    }

    private <V> String otherId(V ingredient) {
        IIngredientHelper<V> helper = runtime.getIngredientManager().getIngredientHelper(ingredient);
        return "fluid " + helper.getIdentifier(ingredient); // non-item ingredients are almost always fluids
    }

    private long amount(ITypedIngredient<?> ingredient) {
        Optional<ItemStack> stack = ingredient.getItemStack();
        if (stack.isPresent()) {
            return stack.get().getCount();
        }
        return otherAmount(ingredient.getIngredient());
    }

    private <V> long otherAmount(V ingredient) {
        return runtime.getIngredientManager().getIngredientHelper(ingredient).getAmount(ingredient);
    }
}
