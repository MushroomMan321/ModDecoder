package com.moddecoded.moddecoder;

import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import net.minecraft.client.Minecraft;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.resources.Identifier;
import net.minecraft.tags.TagKey;
import net.minecraft.world.entity.player.Inventory;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;

/**
 * Pushes the player's inventory ({"type":"inv","items":{id:n},"tags":{"#tag":n},"curios":{slot:{id:n}}}) when it
 * changes, 250 ms after the last change, and once on connect. With Curios installed, what's in the player's Curios
 * slots counts too (in "items" and "tags", and listed by slot in "curios"). No timer: each client tick compares the slots (cheap) and sends only on a change.
 *
 * <p>Tags: the app asks {"type":"tag_count","id":n,"tag":"#c:ingots/steel"}; the answer comes right away and the tag
 * is then counted in every later inv push ("tags"), so checklist steps that need a tag tick off from pushes too.
 * Item tags are synced to the client by the server, so this counts exactly what the server would.
 */
final class InventoryWatcher {
    private static final long DEBOUNCE_MS = 250;
    private static final int MAX_TAGS = 64;

    private static final Set<String> WATCHED_TAGS = ConcurrentHashMap.newKeySet();
    private static volatile boolean sendNow;   // set on connect / new watched tag (any thread)
    private static int[] last = new int[0];   // client thread only
    private static long changedAt;
    private static boolean dirty;

    private InventoryWatcher() {}

    /** Next tick sends the inventory whatever it is (on connect). */
    static void requestSend() {
        sendNow = true;
    }

    /** Client tick. */
    static void tick(Minecraft mc) {
        if (mc.player == null || !AppLink.INSTANCE.isConnected()
                || !ModDecoderConfig.get(ModDecoderConfig.SEND_WORLD_STATE)) {
            last = new int[0];
            return;
        }
        Inventory inv = mc.player.getInventory();
        List<CuriosCompat.Worn> worn = CuriosCompat.equipped(mc.player);
        int n = inv.getContainerSize();
        int[] now = new int[(n + worn.size()) * 2];
        for (int i = 0; i < n + worn.size(); i++) {
            ItemStack s = i < n ? inv.getItem(i) : worn.get(i - n).stack();
            now[i * 2] = s.isEmpty() ? -1 : BuiltInRegistries.ITEM.getId(s.getItem());
            now[i * 2 + 1] = s.getCount();
        }
        long t = System.currentTimeMillis();
        if (!Arrays.equals(now, last)) {
            last = now;
            changedAt = t;
            dirty = true;
        }
        if (sendNow || (dirty && t - changedAt >= DEBOUNCE_MS)) {
            sendNow = false;
            dirty = false;
            AppLink.INSTANCE.send(message(inv, worn));
        }
    }

    private static JsonObject message(Inventory inv, List<CuriosCompat.Worn> worn) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "inv");
        Map<String, Integer> items = new LinkedHashMap<>();
        for (ItemStack s : stacks(inv, worn)) {
            items.merge(BuiltInRegistries.ITEM.getKey(s.getItem()).toString(), s.getCount(), Integer::sum);
        }
        JsonObject io = new JsonObject();
        items.forEach(io::addProperty);
        o.add("items", io);
        if (!worn.isEmpty()) {
            JsonObject curios = new JsonObject();
            for (CuriosCompat.Worn w : worn) {
                JsonObject slot = curios.has(w.slot()) ? curios.getAsJsonObject(w.slot()) : new JsonObject();
                String id = BuiltInRegistries.ITEM.getKey(w.stack().getItem()).toString();
                slot.addProperty(id, (slot.has(id) ? slot.get(id).getAsInt() : 0) + w.stack().getCount());
                curios.add(w.slot(), slot);
            }
            o.add("curios", curios);
        }
        JsonObject tags = new JsonObject();
        for (String tag : WATCHED_TAGS) {
            Integer c = countTag(stacks(inv, worn), tag);
            if (c != null) {
                tags.addProperty(tag, c);
            }
        }
        o.add("tags", tags);
        return o;
    }

    /** {"type":"tag_count","id":n,"tag":"#c:ingots/steel","count":k} (count null for a malformed tag). */
    static JsonObject answerTagCount(Minecraft mc, JsonObject req) {
        String tag = req.has("tag") ? req.get("tag").getAsString() : "";
        JsonObject o = new JsonObject();
        o.addProperty("type", "tag_count");
        if (req.has("id")) {
            o.add("id", req.get("id"));
        }
        o.addProperty("tag", tag);
        Integer c = mc.player == null ? null
                : countTag(stacks(mc.player.getInventory(), CuriosCompat.equipped(mc.player)), tag);
        if (c == null) {
            o.add("count", com.google.gson.JsonNull.INSTANCE);
        } else {
            o.addProperty("count", c);
            if (WATCHED_TAGS.size() < MAX_TAGS) {
                WATCHED_TAGS.add(tag);
            }
        }
        return o;
    }

    /** The non-empty stacks in the inventory (armor and offhand included) and the Curios slots. */
    private static List<ItemStack> stacks(Inventory inv, List<CuriosCompat.Worn> worn) {
        List<ItemStack> out = new ArrayList<>();
        for (int i = 0; i < inv.getContainerSize(); i++) {
            if (!inv.getItem(i).isEmpty()) {
                out.add(inv.getItem(i));
            }
        }
        worn.forEach(w -> out.add(w.stack()));
        return out;
    }

    private static Integer countTag(List<ItemStack> stacks, String tag) {
        Identifier id = Identifier.tryParse(tag.startsWith("#") ? tag.substring(1) : tag);
        if (id == null) {
            return null;
        }
        TagKey<Item> key = TagKey.create(Registries.ITEM, id);
        int c = 0;
        for (ItemStack s : stacks) {
            if (s.is(key)) {
                c += s.getCount();
            }
        }
        return c;
    }
}
