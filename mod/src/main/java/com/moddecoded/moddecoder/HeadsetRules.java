package com.moddecoded.moddecoder;

import com.google.gson.JsonObject;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.entity.player.Player;
import net.minecraft.world.item.ItemStack;
import net.neoforged.neoforge.common.ModConfigSpec;

/**
 * The Decoder Headset rules. The server config decides them: {@code config/moddecoder-server.toml}, or a copy in a
 * world's {@code serverconfig/} folder for that world only. {@link Client} is what this client was told by the
 * server it's on.
 */
public final class HeadsetRules {
    public enum Slot {
        ANY("any"), HEAD("head");

        private final String id;

        Slot(String id) {
            this.id = id;
        }

        public String id() {
            return id;
        }

        static Slot parse(String s) {
            return "head".equalsIgnoreCase(s) ? HEAD : ANY;
        }
    }

    private static final ModConfigSpec.Builder BUILDER = new ModConfigSpec.Builder();

    public static final ModConfigSpec.BooleanValue REQUIRE_HEADSET = BUILDER
            .comment("Players need a Decoder Headset to ask the ModDecoder co-pilot questions.",
                    "When false (the default), ModDecoder works for everyone, headset or not.")
            .define("requireHeadset", false);
    public static final ModConfigSpec.ConfigValue<String> HEADSET_SLOT = BUILDER
            .comment("Where the headset must be when requireHeadset is true:",
                    "\"any\" = anywhere in the inventory, worn included; \"head\" = worn on the head",
                    "(or in any Curios slot, when Curios is installed).")
            // a validator, not defineInList(List.of(...)): that NPEs while writing a new file (List.of rejects null)
            .define("headsetSlot", "any", o -> "any".equals(o) || "head".equals(o));

    public static final ModConfigSpec SPEC = BUILDER.build();

    private HeadsetRules() {
    }

    static Slot configuredSlot() {
        return Slot.parse(HEADSET_SLOT.get());
    }

    /** Does this player have the headset where the rules want it? */
    public static boolean has(Player player, Slot slot) {
        if (player == null) {
            return false;
        }
        if (isHeadset(player.getItemBySlot(EquipmentSlot.HEAD))) {
            return true;
        }
        if (CuriosCompat.isEquipped(player, HeadsetRules::isHeadset)) {
            return true; // any Curios slot counts as worn
        }
        return slot == Slot.ANY && player.getInventory().contains(HeadsetRules::isHeadset);
    }

    private static boolean isHeadset(ItemStack stack) {
        return !stack.isEmpty() && stack.is(ModDecoder.DECODER_HEADSET.get());
    }

    /** What the server told this client. Without a rules payload (a server without ModDecoder) nothing is required. */
    public static final class Client {
        private static volatile boolean received;
        private static volatile boolean required;
        private static volatile Slot slot = Slot.ANY;

        private Client() {
        }

        static void set(boolean required, Slot slot) {
            Client.received = true;
            Client.required = required;
            Client.slot = slot;
        }

        static void reset() {
            received = false;
            required = false;
            slot = Slot.ANY;
        }

        public static boolean received() {
            return received;
        }

        public static boolean required() {
            return required;
        }

        public static Slot slot() {
            return slot;
        }

        /** True when the player may ask: nothing is required, or they have the headset where it's needed. */
        static boolean allows(Player player) {
            return !required || has(player, slot);
        }

        static JsonObject toJson(Player player) {
            JsonObject o = new JsonObject();
            o.addProperty("server_has_mod", received);
            o.addProperty("required", required);
            o.addProperty("slot", slot.id());
            o.addProperty("has_headset", player != null && has(player, slot));
            return o;
        }
    }
}
