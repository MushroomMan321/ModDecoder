package com.moddecoded.moddecoder.rei;

import com.moddecoded.moddecoder.RecipeSource;

/** Only called when REI is loaded (RecipeService checks ModList first), so REI's classes are never touched without it. */
public final class ReiSupport {
    private ReiSupport() {}

    public static RecipeSource create() {
        return new ReiRecipeSource();
    }
}
