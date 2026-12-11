package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.resources.Identifier;
import net.minecraft.server.MinecraftServer;
import net.minecraft.util.context.ContextMap;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.crafting.Ingredient;
import net.minecraft.world.item.crafting.Recipe;
import net.minecraft.world.item.crafting.RecipeHolder;
import net.minecraft.world.item.crafting.display.FurnaceRecipeDisplay;
import net.minecraft.world.item.crafting.display.RecipeDisplay;
import net.minecraft.world.item.crafting.display.ShapedCraftingRecipeDisplay;
import net.minecraft.world.item.crafting.display.ShapelessCraftingRecipeDisplay;
import net.minecraft.world.item.crafting.display.SlotDisplay;
import net.minecraft.world.item.crafting.display.SlotDisplayContext;
import net.minecraft.world.item.crafting.display.SmithingRecipeDisplay;
import net.minecraft.world.item.crafting.display.StonecutterRecipeDisplay;

/**
 * Recipes that make an item, from the server's own RecipeManager: the fallback when no recipe viewer is installed.
 * Server thread only (the integrated server's in single player, or a dedicated server answering a client).
 *
 * <p>Vanilla's recipe displays (crafting, smelting and its relatives, stonecutting, smithing) are read exactly,
 * tags included. Other recipe types can only be found when they provide a recipe display with their result; their
 * inputs come from the recipe's placement info and are marked "partial".
 */
public final class VanillaRecipes {
    public static final String NAME = "vanilla";

    private VanillaRecipes() {}

    public static JsonArray recipesFor(MinecraftServer server, Item target, int max) {
        ContextMap ctx = SlotDisplayContext.fromLevel(server.overworld());
        String targetId = RecipeJson.id(target);
        List<RecipeHolder<?>> holders = new ArrayList<>(server.getRecipeManager().getRecipes());
        // crafting-table recipes first, then by id, so the answer is stable
        holders.sort((a, b) -> {
            int ca = typeId(a.value()).equals(RecipeJson.CRAFTING) ? 0 : 1;
            int cb = typeId(b.value()).equals(RecipeJson.CRAFTING) ? 0 : 1;
            return ca != cb ? Integer.compare(ca, cb)
                    : a.id().identifier().toString().compareTo(b.id().identifier().toString());
        });
        JsonArray out = new JsonArray();
        for (RecipeHolder<?> holder : holders) {
            Recipe<?> recipe = holder.value();
            if (recipe.isSpecial()) {
                continue; // map cloning, fireworks...: no fixed recipe to show
            }
            for (RecipeDisplay display : recipe.display()) {
                if (out.size() >= max) {
                    return out;
                }
                List<ItemStack> result = display.result().resolveForStacks(ctx);
                if (!RecipeJson.makes(result, target)) {
                    continue;
                }
                List<SlotDisplay> inputs = inputs(display);
                boolean partial = inputs == null;
                if (partial) {
                    inputs = recipe.placementInfo().ingredients().stream().map(Ingredient::display).toList();
                }
                List<RecipeJson.Slot> slots = new ArrayList<>();
                for (SlotDisplay sd : inputs) {
                    slots.add(slot(sd, ctx));
                }
                List<String> machines = display.craftingStation().resolveForStacks(ctx).stream()
                        .map(s -> RecipeJson.id(s.getItem())).toList();
                String type = typeId(recipe);
                out.add(RecipeJson.recipe(type, category(type), machines, slots, targetId, List.of(result),
                        partial));
            }
        }
        return out;
    }

    /** The inputs of the vanilla display types, or null for a type this code doesn't know. */
    private static List<SlotDisplay> inputs(RecipeDisplay display) {
        return switch (display) {
            case ShapedCraftingRecipeDisplay d -> d.ingredients();
            case ShapelessCraftingRecipeDisplay d -> d.ingredients();
            case FurnaceRecipeDisplay d -> List.of(d.ingredient()); // the fuel isn't an ingredient
            case StonecutterRecipeDisplay d -> List.of(d.input());
            case SmithingRecipeDisplay d -> List.of(d.template(), d.base(), d.addition());
            default -> null;
        };
    }

    private static RecipeJson.Slot slot(SlotDisplay sd, ContextMap ctx) {
        return switch (sd) {
            case SlotDisplay.TagSlotDisplay t -> new RecipeJson.Slot("#" + t.tag().location(), 1);
            case SlotDisplay.WithRemainder w -> slot(w.input(), ctx); // e.g. a bucket that comes back
            default -> RecipeJson.slot(sd.resolveForStacks(ctx), Optional.empty());
        };
    }

    private static String typeId(Recipe<?> recipe) {
        Identifier id = BuiltInRegistries.RECIPE_TYPE.getKey(recipe.getType());
        return id == null ? "unknown" : id.toString();
    }

    private static String category(String type) {
        String path = type.substring(type.indexOf(':') + 1).replace('_', ' ');
        return Character.toUpperCase(path.charAt(0)) + path.substring(1);
    }
}
