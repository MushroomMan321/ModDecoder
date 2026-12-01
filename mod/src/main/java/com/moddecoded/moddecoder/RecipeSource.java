package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import net.minecraft.world.item.ItemStack;

/**
 * Where recipes come from. The JEI plugin (package {@code jei}, only loaded by JEI itself) installs one when JEI's
 * runtime is ready; without JEI there is none and recipe requests answer with an error. This interface has no JEI
 * types in it, so always-loaded code can use it safely.
 */
public interface RecipeSource {
    /** The recipes that make {@code stack}, as JSON objects; at most {@code max}. Client thread only. */
    JsonArray recipesFor(ItemStack stack, int max);

    /** Short name for logs and replies, e.g. "JEI". */
    String name();
}
