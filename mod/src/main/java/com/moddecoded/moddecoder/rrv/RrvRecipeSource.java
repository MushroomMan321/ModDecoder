package com.moddecoded.moddecoder.rrv;

import cc.cassian.rrv.api.ActionType;
import cc.cassian.rrv.api.recipe.ItemView;
import cc.cassian.rrv.api.recipe.ReliableClientRecipe;
import cc.cassian.rrv.client.recipe.ClientRecipeCache;
import cc.cassian.rrv.common.overlay.itemlist.view.ItemViewOverlay;
import cc.cassian.rrv.common.recipe.inventory.SlotContent;
import com.google.gson.JsonArray;
import com.moddecoded.moddecoder.RecipeJson;
import com.moddecoded.moddecoder.RecipeSource;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import net.minecraft.world.item.ItemStack;

/**
 * Recipes that make an item, read from RRV (Reliable Recipe Viewer): its client recipe cache's recipes by result
 * ({@code ClientRecipeCache.getRecipesForCraftingOutput}, what its screen shows), each recipe's ingredient slots
 * (the slot's item tag when RRV knows it), results and the type's workstations. RRV has no public "lookup" API, so
 * this uses the same public classes its own screens do.
 */
final class RrvRecipeSource implements RecipeSource {
    private static final int MAX_PER_TYPE = 3;

    @Override
    public String name() {
        return "RRV";
    }

    @Override
    public boolean showRecipes(ItemStack stack) {
        ItemViewOverlay.INSTANCE.openRecipeView(stack, ActionType.RESULT);
        return true;
    }

    @Override
    public JsonArray recipesFor(ItemStack stack, int max) {
        String target = RecipeJson.id(stack.getItem());
        JsonArray out = new JsonArray();
        Map<String, Integer> perType = new HashMap<>();
        for (ReliableClientRecipe recipe : ClientRecipeCache.INSTANCE.getRecipesForCraftingOutput(stack)) {
            if (out.size() >= max) {
                break;
            }
            if (recipe == null) {
                continue;
            }
            String type = recipe.getType().getId().toString();
            if (perType.merge(type, 1, Integer::sum) > MAX_PER_TYPE) {
                continue;
            }
            List<RecipeJson.Slot> inputs = new ArrayList<>();
            for (SlotContent slot : recipe.getIngredients()) {
                if (slot != null) {
                    inputs.add(RecipeJson.slot(slot.getValidContents(), slot.getItemTag()));
                }
            }
            List<List<ItemStack>> outputs = new ArrayList<>();
            for (SlotContent slot : recipe.getResults()) {
                if (slot != null) {
                    outputs.add(slot.getValidContents());
                }
            }
            if (outputs.stream().noneMatch(o -> RecipeJson.makes(o, stack.getItem()))) {
                continue;
            }
            List<String> machines = new ArrayList<>();
            ItemView.getWorkstations(recipe.getType()).forEach(t -> machines.add(t.item().getRegisteredName()));
            out.add(RecipeJson.recipe(type, recipe.getType().getDisplayName().getString(), machines, inputs, target,
                    outputs, false));
        }
        return out;
    }
}
