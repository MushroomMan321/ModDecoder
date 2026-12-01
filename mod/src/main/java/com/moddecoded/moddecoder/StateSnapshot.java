package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.LinkedHashMap;
import java.util.Map;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.gui.screens.inventory.AbstractContainerScreen;
import net.minecraft.client.player.LocalPlayer;
import net.minecraft.core.BlockPos;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.world.Container;
import net.minecraft.world.Nameable;
import net.minecraft.world.entity.Entity;
import net.minecraft.world.entity.LivingEntity;
import net.minecraft.world.entity.player.Inventory;
import net.minecraft.world.inventory.AbstractContainerMenu;
import net.minecraft.world.inventory.AbstractFurnaceMenu;
import net.minecraft.world.inventory.Slot;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.level.block.entity.BlockEntity;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.phys.BlockHitResult;
import net.minecraft.world.phys.EntityHitResult;
import net.minecraft.world.phys.HitResult;
import net.neoforged.fml.ModList;

/**
 * What the client can see right now, as compact JSON (a few hundred bytes to ~2 KB). Only what the client
 * legitimately has: block states and synced block entity data, the open menu's slots, the player's own inventory.
 * Call on the client thread.
 */
final class StateSnapshot {
    private static final int MAX_CONTENTS = 27;

    private StateSnapshot() {}

    static final int NEARBY_RADIUS = 4;
    static final int NEARBY_MAX = 12;

    static JsonObject build(Minecraft mc) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "state");
        if (!ModDecoderConfig.get(ModDecoderConfig.SEND_WORLD_STATE)) {
            o.addProperty("disabled", true); // turned off in the mod's settings
            return o;
        }
        LocalPlayer player = mc.player;
        if (player == null || mc.level == null) {
            o.addProperty("in_world", false);
            o.add("screen", screen(mc.screen));
            return o;
        }
        o.addProperty("in_world", true);
        o.add("world", WorldKey.json(mc));
        BlockPos pos = player.blockPosition();
        o.addProperty("dimension", mc.level.dimension().identifier().toString());
        o.addProperty("biome", mc.level.getBiome(pos).unwrapKey().map(k -> k.identifier().toString()).orElse("?"));
        o.add("pos", pos(pos));
        o.addProperty("facing", player.getDirection().getName());
        o.addProperty("pitch", Math.round(player.getXRot()));
        if (mc.gameMode != null) {
            o.addProperty("game_mode", mc.gameMode.getPlayerMode().getName());
        }
        o.add("main_hand", item(player.getMainHandItem()));
        o.add("off_hand", item(player.getOffhandItem()));
        HitResult hit = mc.hitResult;
        if (hit instanceof BlockHitResult bh && hit.getType() == HitResult.Type.BLOCK) {
            o.add("block", block(mc, bh));
        } else if (hit instanceof EntityHitResult eh && hit.getType() == HitResult.Type.ENTITY) {
            o.add("entity", entity(eh.getEntity()));
        }
        JsonObject screen = screen(mc.screen);
        if (screen != null) {
            o.add("screen", screen);
        }
        o.add("nearby", nearby(mc, pos));
        return o;
    }

    /** Distinct non-air blocks within NEARBY_RADIUS of the player, most first: {id: count} (at most NEARBY_MAX). */
    private static JsonObject nearby(Minecraft mc, BlockPos center) {
        Map<String, Integer> counts = new java.util.HashMap<>();
        BlockPos a = center.offset(-NEARBY_RADIUS, -NEARBY_RADIUS, -NEARBY_RADIUS);
        BlockPos b = center.offset(NEARBY_RADIUS, NEARBY_RADIUS, NEARBY_RADIUS);
        for (BlockPos p : BlockPos.betweenClosed(a, b)) {
            BlockState st = mc.level.getBlockState(p);
            if (!st.isAir()) {
                counts.merge(BuiltInRegistries.BLOCK.getKey(st.getBlock()).toString(), 1, Integer::sum);
            }
        }
        JsonObject o = new JsonObject();
        counts.entrySet().stream().sorted((x, y) -> y.getValue() - x.getValue()).limit(NEARBY_MAX)
                .forEach(e -> o.addProperty(e.getKey(), e.getValue()));
        return o;
    }

    private static JsonObject block(Minecraft mc, BlockHitResult hit) {
        BlockPos p = hit.getBlockPos();
        BlockState state = mc.level.getBlockState(p);
        JsonObject b = new JsonObject();
        String id = BuiltInRegistries.BLOCK.getKey(state.getBlock()).toString();
        b.addProperty("id", id);
        b.addProperty("name", state.getBlock().getName().getString());
        b.addProperty("mod", modName(id));
        b.add("pos", pos(p));
        b.addProperty("side", hit.getDirection().getName());
        JsonObject props = new JsonObject();
        state.getValues().forEach(v -> props.addProperty(v.property().getName(), String.valueOf(v.value())));
        if (props.size() > 0) {
            b.add("state", props);
        }
        JsonObject around = new JsonObject(); // what's beside it, so "what is next to it" isn't guessed from pixels
        for (net.minecraft.core.Direction d : net.minecraft.core.Direction.Plane.HORIZONTAL) {
            BlockState n = mc.level.getBlockState(p.relative(d));
            around.addProperty(d.getName(), BuiltInRegistries.BLOCK.getKey(n.getBlock()).toString());
        }
        b.add("neighbors", around);
        BlockEntity be = mc.level.getBlockEntity(p);
        if (be != null) {
            b.addProperty("block_entity", BuiltInRegistries.BLOCK_ENTITY_TYPE.getKey(be.getType()) + "");
            if (be instanceof Nameable n && n.hasCustomName() && n.getCustomName() != null) {
                b.addProperty("custom_name", n.getCustomName().getString());
            }
            if (be instanceof Container c) {
                // Only what the server synced to this client: often empty for chests and machines until opened.
                JsonObject contents = counts(c, 0, c.getContainerSize());
                if (contents.size() > 0) {
                    b.add("contents", contents);
                }
            }
        }
        return b;
    }

    private static JsonObject entity(Entity e) {
        JsonObject o = new JsonObject();
        o.addProperty("type", BuiltInRegistries.ENTITY_TYPE.getKey(e.getType()).toString());
        o.addProperty("name", e.getName().getString());
        if (e instanceof LivingEntity le) {
            o.addProperty("health", Math.round(le.getHealth() * 10) / 10.0);
            o.addProperty("max_health", Math.round(le.getMaxHealth() * 10) / 10.0);
        }
        return o;
    }

    private static JsonObject screen(Screen s) {
        if (s == null) {
            return null;
        }
        JsonObject o = new JsonObject();
        o.addProperty("title", s.getTitle().getString());
        o.addProperty("class", s.getClass().getName());
        if (s instanceof AbstractContainerScreen<?> cs) {
            AbstractContainerMenu menu = cs.getMenu();
            // the open container's own slots (synced to the client while it is open), not the player's
            Map<String, Integer> slots = new LinkedHashMap<>();
            for (Slot slot : menu.slots) {
                if (!(slot.container instanceof Inventory) && !slot.getItem().isEmpty() && slots.size() < MAX_CONTENTS) {
                    slots.merge(id(slot.getItem()), slot.getItem().getCount(), Integer::sum);
                }
            }
            JsonObject so = new JsonObject();
            slots.forEach(so::addProperty);
            o.add("slots", so);
            if (menu instanceof AbstractFurnaceMenu fm) {
                o.addProperty("lit", fm.isLit());
                o.addProperty("cook_progress", Math.round(fm.getBurnProgress() * 100) / 100.0);
                o.addProperty("fuel_left", Math.round(fm.getLitProgress() * 100) / 100.0);
            }
        }
        return o;
    }

    static JsonObject counts(Container c, int from, int to) {
        Map<String, Integer> m = new LinkedHashMap<>();
        for (int i = from; i < to; i++) {
            ItemStack s = c.getItem(i);
            if (!s.isEmpty()) {
                m.merge(id(s), s.getCount(), Integer::sum);
            }
        }
        JsonObject o = new JsonObject();
        m.entrySet().stream().limit(MAX_CONTENTS).forEach(e -> o.addProperty(e.getKey(), e.getValue()));
        return o;
    }

    private static JsonObject item(ItemStack s) {
        JsonObject o = new JsonObject();
        if (s.isEmpty()) {
            o.addProperty("id", "minecraft:air");
            return o;
        }
        o.addProperty("id", id(s));
        o.addProperty("count", s.getCount());
        o.addProperty("name", s.getHoverName().getString());
        return o;
    }

    static String id(ItemStack s) {
        return BuiltInRegistries.ITEM.getKey(s.getItem()).toString();
    }

    private static String modName(String id) {
        String ns = id.substring(0, Math.max(0, id.indexOf(':')));
        return ModList.get().getModContainerById(ns).map(c -> c.getModInfo().getDisplayName()).orElse(ns);
    }

    private static JsonArray pos(BlockPos p) {
        JsonArray a = new JsonArray();
        a.add(p.getX());
        a.add(p.getY());
        a.add(p.getZ());
        return a;
    }
}
