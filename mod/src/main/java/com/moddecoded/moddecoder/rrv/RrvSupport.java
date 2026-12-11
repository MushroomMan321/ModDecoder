package com.moddecoded.moddecoder.rrv;

import com.moddecoded.moddecoder.RecipeSource;

/** Only called when RRV is loaded (RecipeService checks ModList first), so RRV's classes are never touched without it. */
public final class RrvSupport {
    private RrvSupport() {}

    public static RecipeSource create() {
        return new RrvRecipeSource();
    }
}
