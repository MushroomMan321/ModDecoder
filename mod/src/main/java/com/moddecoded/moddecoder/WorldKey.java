package com.moddecoded.moddecoder;

import com.google.gson.JsonObject;
import net.minecraft.client.Minecraft;
import net.minecraft.client.multiplayer.ServerData;

/** Which world the player is in, as a stable key: "server:host:port" or "local:World name"; null outside a world. */
final class WorldKey {
    private WorldKey() {}

    static String key(Minecraft mc) {
        if (mc.level == null) {
            return null;
        }
        if (mc.getSingleplayerServer() != null) {
            return "local:" + mc.getSingleplayerServer().getWorldData().getLevelName();
        }
        ServerData server = mc.getCurrentServer();
        return server != null ? "server:" + server.ip.toLowerCase(java.util.Locale.ROOT) : "unknown";
    }

    static String name(Minecraft mc) {
        if (mc.getSingleplayerServer() != null) {
            return mc.getSingleplayerServer().getWorldData().getLevelName();
        }
        ServerData server = mc.getCurrentServer();
        return server != null ? server.name : null;
    }

    static JsonObject json(Minecraft mc) {
        JsonObject o = new JsonObject();
        String key = key(mc);
        if (key != null) {
            o.addProperty("key", key);
            o.addProperty("name", name(mc));
        }
        return o;
    }

    /** Safe file name for a key. */
    static String fileName(String key) {
        String s = key.replaceAll("[^A-Za-z0-9._-]+", "_");
        return (s.length() > 80 ? s.substring(0, 80) : s) + ".json";
    }
}
