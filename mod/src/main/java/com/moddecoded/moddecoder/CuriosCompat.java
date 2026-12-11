package com.moddecoded.moddecoder;

import com.moddecoded.moddecoder.curios.CuriosSupport;
import java.util.List;
import java.util.function.Predicate;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import net.neoforged.fml.ModList;

/**
 * Curios, when it's installed: the player's Curios slots count for the headset rules and the inventory the app
 * sees. Without Curios every method answers "nothing there" and the curios package is never loaded.
 */
public final class CuriosCompat {
    private static Boolean loaded;

    private CuriosCompat() {}

    /** One stack in a Curios slot. */
    public record Worn(String slot, ItemStack stack) {}

    public static boolean loaded() {
        if (loaded == null) {
            loaded = ModList.get() != null && ModList.get().isLoaded("curios");
        }
        return loaded;
    }

    public static boolean isEquipped(Player player, Predicate<ItemStack> filter) {
        if (!loaded() || player == null) {
            return false;
        }
        try {
            return CuriosSupport.isEquipped(player, filter);
        } catch (LinkageError | RuntimeException e) { // a Curios version whose API changed: as if it weren't there
            disable(e);
            return false;
        }
    }

    public static List<Worn> equipped(Player player) {
        if (!loaded() || player == null) {
            return List.of();
        }
        try {
            return CuriosSupport.equipped(player);
        } catch (LinkageError | RuntimeException e) {
            disable(e);
            return List.of();
        }
    }

    private static void disable(Throwable e) {
        loaded = false;
        ModDecoder.LOGGER.warn("ModDecoder: can't read Curios slots, carrying on without them", e);
    }
}
