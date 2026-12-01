package com.moddecoded.moddecoder;

import java.net.URI;
import net.neoforged.neoforge.common.ModConfigSpec;

/** Client config: config/moddecoder-client.toml (also editable in Mods > ModDecoder > Config). */
public final class ModDecoderConfig {
    private static final ModConfigSpec.Builder BUILDER = new ModConfigSpec.Builder();

    public static final ModConfigSpec.ConfigValue<String> APP_URL = BUILDER
            .comment("WebSocket address of the ModDecoder app (app/assist.py).")
            .define("appUrl", "ws://127.0.0.1:8771", ModDecoderConfig::isWebSocketUrl);

    public static final ModConfigSpec.IntValue RECONNECT_SECONDS = BUILDER
            .comment("Seconds between quiet reconnect attempts while the app isn't running.")
            .defineInRange("reconnectSeconds", 3, 1, 60);

    public static final ModConfigSpec.IntValue BOX_WIDTH_PERCENT = BUILDER
            .comment("Maximum width of the answer box, in percent of the screen width.")
            .defineInRange("boxWidthPercent", 40, 20, 90);

    public static final ModConfigSpec.IntValue ANSWER_SECONDS = BUILDER
            .comment("Seconds an answer stays on screen after its last update (0 = until the app hides it).")
            .defineInRange("answerSeconds", 30, 0, 600);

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

    /** The configured URL, or the default before the config has loaded. */
    static String appUrl() {
        try {
            return APP_URL.get();
        } catch (IllegalStateException notLoadedYet) {
            return APP_URL.getDefault();
        }
    }

    static int reconnectSeconds() {
        try {
            return RECONNECT_SECONDS.getAsInt();
        } catch (IllegalStateException notLoadedYet) {
            return RECONNECT_SECONDS.getDefault();
        }
    }

    static int boxWidthPercent() {
        try {
            return BOX_WIDTH_PERCENT.getAsInt();
        } catch (IllegalStateException notLoadedYet) {
            return BOX_WIDTH_PERCENT.getDefault();
        }
    }

    static int answerSeconds() {
        try {
            return ANSWER_SECONDS.getAsInt();
        } catch (IllegalStateException notLoadedYet) {
            return ANSWER_SECONDS.getDefault();
        }
    }
}
