package com.moddecoded.moddecoder;

import com.google.gson.JsonObject;
import java.util.Arrays;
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
 * Pushes the player's inventory ({"type":"inv","items":{id:n},"tags":{"#tag":n}}) when it changes, 250 ms after the
 * last change, and once on connect. No timer: each client tick compares the slots (cheap) and sends only on a change.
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
        int n = inv.getContainerSize();
        int[] now = new int[n * 2];
        for (int i = 0; i < n; i++) {
            ItemStack s = inv.getItem(i);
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
            AppLink.INSTANCE.send(message(inv));
        }
    }

    private static JsonObject message(Inventory inv) {
        JsonObject o = new JsonObject();
        o.addProperty("type", "inv");
        o.add("items", StateSnapshot.counts(inv, 0, inv.getContainerSize()));
        JsonObject tags = new JsonObject();
        for (String tag : WATCHED_TAGS) {
            Integer c = countTag(inv, tag);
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
        Integer c = mc.player == null ? null : countTag(mc.player.getInventory(), tag);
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

    private static Integer countTag(Inventory inv, String tag) {
        Identifier id = Identifier.tryParse(tag.startsWith("#") ? tag.substring(1) : tag);
        if (id == null) {
            return null;
        }
        TagKey<Item> key = TagKey.create(Registries.ITEM, id);
        int c = 0;
        for (int i = 0; i < inv.getContainerSize(); i++) {
            ItemStack s = inv.getItem(i);
            if (!s.isEmpty() && s.is(key)) {
                c += s.getCount();
            }
        }
        return c;
    }
}
