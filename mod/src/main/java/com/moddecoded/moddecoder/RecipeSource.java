package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import java.util.concurrent.CompletableFuture;
import net.minecraft.world.item.ItemStack;

/**
 * Where recipes come from: a recipe viewer (JEI, REI, RRV: each in its own package, only loaded when that viewer is
 * installed) or, without one, the game's own recipes ({@link VanillaRecipes}). See {@link RecipeService} for the
 * order. This interface has no viewer types in it, so always-loaded code can use it safely.
 */
public interface RecipeSource {
    /** The recipes that make {@code stack}, as JSON objects; at most {@code max}. Client thread only. */
    JsonArray recipesFor(ItemStack stack, int max);

    /** The same, for sources that have to ask another thread or the server. Called on the client thread. */
    default CompletableFuture<JsonArray> recipesForAsync(ItemStack stack, int max) {
        return CompletableFuture.completedFuture(recipesFor(stack, max));
    }

    /** Opens the recipe viewer's screen with the recipes that make {@code stack}; false if it can't. */
    default boolean showRecipes(ItemStack stack) {
        return false;
    }

    /** Short name for logs and replies, e.g. "JEI". */
    String name();
}
