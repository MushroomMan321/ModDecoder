package com.moddecoded.moddecoder.curios;

import com.moddecoded.moddecoder.CuriosCompat;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Predicate;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import top.theillusivec4.curios.api.CuriosApi;
import top.theillusivec4.curios.api.SlotResult;

/**
 * Reads a player's Curios slots. Only called when Curios is loaded ({@code CuriosCompat} checks ModList first), so
 * Curios' classes are never touched without it. Curios syncs the player's own curios to their client, so this works
 * on the client as well as the server.
 */
public final class CuriosSupport {
    private CuriosSupport() {}

    /** True when a stack matching {@code filter} is equipped in any Curios slot (cosmetic slots not included). */
    public static boolean isEquipped(Player player, Predicate<ItemStack> filter) {
        return CuriosApi.getCuriosInventory(player).map(h -> h.isEquipped(filter)).orElse(false);
    }

    /** Every non-empty stack in the player's Curios slots, as (slot type, stack); cosmetic slots not included. */
    public static List<CuriosCompat.Worn> equipped(Player player) {
        List<CuriosCompat.Worn> out = new ArrayList<>();
        CuriosApi.getCuriosInventory(player).ifPresent(h -> {
            for (SlotResult r : h.findCurios(s -> !s.isEmpty())) {
                if (!r.slotContext().cosmetic()) {
                    out.add(new CuriosCompat.Worn(r.slotContext().identifier(), r.stack()));
                }
            }
        });
        return out;
    }
}
