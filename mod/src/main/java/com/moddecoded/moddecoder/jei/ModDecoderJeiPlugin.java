package com.moddecoded.moddecoder.jei;

import com.moddecoded.moddecoder.ModDecoder;
import com.moddecoded.moddecoder.RecipeService;
import mezz.jei.api.IModPlugin;
import mezz.jei.api.JeiPlugin;
import mezz.jei.api.runtime.IJeiRuntime;
import net.minecraft.resources.Identifier;

/**
 * Found and loaded by JEI only (annotation scan), so nothing in this package is touched when JEI is absent.
 * Hands JEI's runtime to {@link RecipeService} as a recipe source.
 */
@JeiPlugin
public final class ModDecoderJeiPlugin implements IModPlugin {
    @Override
    public Identifier getPluginUid() {
        return Identifier.fromNamespaceAndPath(ModDecoder.MODID, "recipes");
    }

    @Override
    public void onRuntimeAvailable(IJeiRuntime jeiRuntime) {
        RecipeService.setSource(new JeiRecipeSource(jeiRuntime));
    }

    @Override
    public void onRuntimeUnavailable() {
        RecipeService.setSource(null);
    }
}
