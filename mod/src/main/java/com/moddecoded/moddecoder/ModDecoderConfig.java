package com.moddecoded.moddecoder;

import java.net.URI;
import net.neoforged.neoforge.common.ModConfigSpec;

/** Client config: config/moddecoder-client.toml, also in Mods > ModDecoder > Config (NeoForge's screen). */
public final class ModDecoderConfig {
    public enum BoxPosition { TOP_CENTER, TOP_LEFT, TOP_RIGHT }

    public enum Corner { TOP_LEFT, TOP_RIGHT, BOTTOM_LEFT, BOTTOM_RIGHT }

    private static final ModConfigSpec.Builder BUILDER = new ModConfigSpec.Builder();

    // ---- connection
    public static final ModConfigSpec.ConfigValue<String> APP_URL = BUILDER
            .comment("WebSocket address of the ModDecoder app (app/assist.py).")
            .define("appUrl", "ws://127.0.0.1:8771", ModDecoderConfig::isWebSocketUrl);
    public static final ModConfigSpec.IntValue RECONNECT_SECONDS = BUILDER
            .comment("Seconds between quiet reconnect attempts while the app isn't running.")
            .defineInRange("reconnectSeconds", 3, 1, 60);

    // ---- answer box
    public static final ModConfigSpec.BooleanValue SHOW_ANSWER_BOX = BUILDER
            .comment("Show the co-pilot's answer box.")
            .define("showAnswerBox", true);
    public static final ModConfigSpec.EnumValue<BoxPosition> BOX_POSITION = BUILDER
            .comment("Where the answer box goes.")
            .defineEnum("answerBoxPosition", BoxPosition.TOP_CENTER);
    public static final ModConfigSpec.IntValue BOX_WIDTH_PERCENT = BUILDER
            .comment("Maximum width of the answer box, in percent of the screen width.")
            .defineInRange("boxWidthPercent", 40, 20, 90);
    public static final ModConfigSpec.IntValue BOX_OPACITY = BUILDER
            .comment("Answer box background opacity, in percent.")
            .defineInRange("boxOpacity", 70, 0, 100);
    public static final ModConfigSpec.IntValue ANSWER_SECONDS = BUILDER
            .comment("Seconds an answer stays on screen after its last update (0 = until the app hides it).")
            .defineInRange("answerSeconds", 30, 0, 600);

    // ---- notes
    public static final ModConfigSpec.BooleanValue SHOW_NOTES = BUILDER
            .comment("Show pinned notes.")
            .define("showNotes", true);
    public static final ModConfigSpec.EnumValue<Corner> NOTES_CORNER = BUILDER
            .comment("Screen corner for pinned notes.")
            .defineEnum("notesCorner", Corner.BOTTOM_RIGHT);
    public static final ModConfigSpec.IntValue NOTES_OPACITY = BUILDER
            .comment("Pinned notes opacity, in percent (background and text).")
            .defineInRange("notesOpacity", 60, 10, 100);

    // ---- checklist
    public static final ModConfigSpec.BooleanValue SHOW_CHECKLIST = BUILDER
            .comment("Show the checklist panel.")
            .define("showChecklist", true);
    public static final ModConfigSpec.EnumValue<Corner> CHECKLIST_CORNER = BUILDER
            .comment("Screen corner for the checklist panel (top-right is shared with toasts, which cover it).")
            .defineEnum("checklistCorner", Corner.TOP_LEFT);
    public static final ModConfigSpec.BooleanValue CHECKLIST_COLLAPSED = BUILDER
            .comment("Show the checklist as one line (\"Title 3/9\").")
            .define("checklistCollapsed", false);

    // ---- what the app may use
    public static final ModConfigSpec.BooleanValue SEND_SCREENSHOT = BUILDER
            .comment("Let the app send a screenshot of the game with each question.")
            .define("sendScreenshot", true);
    public static final ModConfigSpec.BooleanValue SEND_WORLD_STATE = BUILDER
            .comment("Send what you're looking at, held items, nearby blocks and inventory to the app.")
            .define("sendWorldState", true);

    static final ModConfigSpec SPEC = BUILDER.build();

    private ModDecoderConfig() {}

    private static boolean isWebSocketUrl(Object o) {
        if (!(o instanceof String s)) {
            return false;
        }
        try {
            String scheme = URI.create(s).getScheme();
            return "ws".equalsIgnoreCase(scheme) || "wss".equalsIgnoreCase(scheme);
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    /** The value, or its default before the config has loaded. */
    static <T> T get(ModConfigSpec.ConfigValue<T> v) {
        try {
            return v.get();
        } catch (IllegalStateException notLoadedYet) {
            return v.getDefault();
        }
    }

    static String appUrl() { return get(APP_URL); }
    static int reconnectSeconds() { return get(RECONNECT_SECONDS); }
    static int boxWidthPercent() { return get(BOX_WIDTH_PERCENT); }
    static int answerSeconds() { return get(ANSWER_SECONDS); }

    /** Alpha (0-255) for a percentage value. */
    static int alpha(ModConfigSpec.ConfigValue<Integer> percent) {
        return Math.round(get(percent) * 2.55f);
    }

    /** Changes a setting from the game (a keybind) and writes the file. */
    static void set(ModConfigSpec.BooleanValue v, boolean value) {
        v.set(value);
        v.save();
    }
}
