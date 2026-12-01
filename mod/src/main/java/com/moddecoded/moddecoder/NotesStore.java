package com.moddecoded.moddecoder;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import com.google.gson.reflect.TypeToken;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import net.neoforged.fml.loading.FMLPaths;

/**
 * Pinned notes, per world, in config/moddecoder/notes/&lt;world&gt;.json. The app adds them ("pin that", the pin key) and
 * later replaces the text with Claude's two-line version; the history screen removes them. Client thread only.
 */
final class NotesStore {
    static final int MAX_NOTES = 12;

    record Note(String id, String q, String text, long t) {}

    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().create();
    private static String world;          // key of the loaded world, or null
    private static List<Note> notes = new ArrayList<>();

    private NotesStore() {}

    static List<Note> all() {
        return notes;
    }

    /** Loads the notes of this world (null: none, left a world). */
    static void load(String worldKey) {
        world = worldKey;
        notes = new ArrayList<>();
        if (worldKey == null) {
            return;
        }
        Path f = file(worldKey);
        try {
            if (Files.exists(f)) {
                List<Note> read = GSON.fromJson(Files.readString(f, StandardCharsets.UTF_8),
                        new TypeToken<List<Note>>() {}.getType());
                if (read != null) {
                    notes = new ArrayList<>(read);
                }
            }
        } catch (IOException | RuntimeException e) {
            ModDecoder.LOGGER.warn("ModDecoder: can't read notes {}", f, e);
        }
    }

    static void add(String id, String q, String text) {
        if (world == null || text == null || text.isBlank()) {
            return;
        }
        notes.removeIf(n -> n.id().equals(id));
        notes.add(new Note(id, q == null ? "" : q, text.strip(), System.currentTimeMillis()));
        while (notes.size() > MAX_NOTES) {
            notes.removeFirst();
        }
        save();
    }

    static void update(String id, String text) {
        for (int i = 0; i < notes.size(); i++) {
            Note n = notes.get(i);
            if (n.id().equals(id) && text != null && !text.isBlank()) {
                notes.set(i, new Note(n.id(), n.q(), text.strip(), n.t()));
                save();
                return;
            }
        }
    }

    static void remove(String id) {
        if (notes.removeIf(n -> n.id().equals(id))) {
            save();
        }
    }

    private static void save() {
        if (world == null) {
            return;
        }
        Path f = file(world);
        try {
            Files.createDirectories(f.getParent());
            Files.writeString(f, GSON.toJson(notes), StandardCharsets.UTF_8);
        } catch (IOException e) {
            ModDecoder.LOGGER.warn("ModDecoder: can't save notes {}", f, e);
        }
    }

    private static Path file(String worldKey) {
        return FMLPaths.CONFIGDIR.get().resolve("moddecoder").resolve("notes").resolve(WorldKey.fileName(worldKey));
    }
}
