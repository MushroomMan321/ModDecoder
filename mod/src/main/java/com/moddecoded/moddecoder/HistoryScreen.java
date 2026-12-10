package com.moddecoded.moddecoder;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.List;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.Tooltip;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.network.chat.Component;
import net.minecraft.util.FormattedCharSequence;

/**
 * Past questions for this world (from the app's work/history.jsonl) with Pin / Copy / Good / Wrong / Delete, and a
 * Notes tab to remove pinned notes. Scroll with the mouse wheel.
 */
final class HistoryScreen extends Screen {
    private static final int TOP = 36;
    private static final int ROW_H = 52;
    private static final int BTN_W = 34;

    private record Item(String id, String q, String a, Integer rating) {}

    private boolean notesTab;
    private List<Item> items = new ArrayList<>();
    private String status = "Loading...";
    private int scroll;

    HistoryScreen(boolean notesTab) {
        super(Component.literal("ModDecoder"));
        this.notesTab = notesTab;
        if (!AppLink.INSTANCE.isConnected()) {
            status = "The ModDecoder app is not connected: history comes from the app.";
        } else {
            AppLink.INSTANCE.requestHistory(this::onHistory);
        }
    }

    private void onHistory(JsonObject reply) {
        List<Item> list = new ArrayList<>();
        for (JsonElement e : reply.getAsJsonArray("items")) {
            JsonObject o = e.getAsJsonObject();
            list.add(new Item(o.get("id").getAsString(), o.get("q").getAsString(), o.get("a").getAsString(),
                    o.has("rating") && !o.get("rating").isJsonNull() ? o.get("rating").getAsInt() : null));
        }
        items = list;
        status = list.isEmpty() ? "No questions asked in this world yet." : null;
        if (Minecraft.getInstance().screen == this) {
            rebuildWidgets();
        }
    }

    private int rowsFit() {
        return Math.max(1, (height - TOP - 30) / ROW_H);
    }

    private int count() {
        return notesTab ? NotesStore.all().size() : items.size();
    }

    @Override
    protected void init() {
        scroll = Math.max(0, Math.min(scroll, count() - rowsFit()));
        int cx = width / 2;
        addRenderableWidget(Button.builder(Component.literal("Answers"), b -> tab(false))
                .bounds(cx - 102, 8, 100, 20).build()).active = notesTab;
        addRenderableWidget(Button.builder(Component.literal("Notes (" + NotesStore.all().size() + ")"), b -> tab(true))
                .bounds(cx + 2, 8, 100, 20).build()).active = !notesTab;
        addRenderableWidget(Button.builder(Component.literal("Done"), b -> onClose())
                .bounds(cx - 50, height - 26, 100, 20).build());
        int right = Math.min(width - 10, cx + 230);
        for (int i = 0; i < rowsFit(); i++) {
            int idx = scroll + i;
            if (idx >= count()) {
                break;
            }
            int y = TOP + i * ROW_H;
            if (notesTab) {
                NotesStore.Note n = NotesStore.all().get(NotesStore.all().size() - 1 - idx); // newest first
                addRenderableWidget(Button.builder(Component.literal("Remove"), b -> {
                    NotesStore.remove(n.id());
                    rebuildWidgets();
                }).bounds(right - 50, y, 50, 16).build());
            } else {
                Item it = items.get(idx);
                int x = right - 5 * (BTN_W + 2);
                button("Pin", "Pin as a note in the corner", x, y, () -> pin(it));
                button("Copy", "Copy the question and answer", x + (BTN_W + 2), y,
                        () -> minecraft.keyboardHandler.setClipboard(it.q() + "\n" + it.a()));
                button("Good", "Rate this answer good", x + 2 * (BTN_W + 2), y, () -> rate(it, 1));
                button("Wrong", "Rate this answer wrong", x + 3 * (BTN_W + 2), y, () -> rate(it, -1));
                button("Del", "Delete from history", x + 4 * (BTN_W + 2), y, () -> {
                    AppLink.INSTANCE.sendSimple("history_delete", "qid", it.id());
                    items.remove(it);
                    rebuildWidgets();
                });
            }
        }
    }

    private void button(String label, String tip, int x, int y, Runnable r) {
        addRenderableWidget(Button.builder(Component.literal(label), b -> r.run()).bounds(x, y, BTN_W, 16)
                .tooltip(Tooltip.create(Component.literal(tip))).build());
    }

    private void tab(boolean notes) {
        notesTab = notes;
        scroll = 0;
        rebuildWidgets();
    }

    private void pin(Item it) {
        if (AppLink.INSTANCE.isConnected()) {
            JsonObject o = new JsonObject();
            o.addProperty("type", "pin");
            o.addProperty("qid", it.id());
            o.addProperty("q", it.q());
            o.addProperty("a", it.a());
            AppLink.INSTANCE.send(o);
        } else {
            NotesStore.add(it.id(), it.q(), it.a());
        }
    }

    private void rate(Item it, int value) {
        ModDecoderClient.rate(it.id(), value);
        items.set(items.indexOf(it), new Item(it.id(), it.q(), it.a(), value));
    }

    @Override
    public boolean mouseScrolled(double x, double y, double scrollX, double scrollY) {
        int max = Math.max(0, count() - rowsFit());
        int next = Math.max(0, Math.min(max, scroll - (int) Math.signum(scrollY)));
        if (next != scroll) {
            scroll = next;
            rebuildWidgets();
        }
        return true;
    }

    @Override
    public void extractRenderState(GuiGraphicsExtractor g, int mouseX, int mouseY, float a) {
        super.extractRenderState(g, mouseX, mouseY, a);
        int cx = width / 2;
        int left = Math.max(10, cx - 230);
        int right = Math.min(width - 10, cx + 230);
        int textW = right - left - (notesTab ? 56 : 5 * (BTN_W + 2) + 4);
        String conn = AppLink.INSTANCE.isConnected() ? "app connected" : "app not connected";
        g.text(font, Component.literal(conn), 6, 6, AppLink.INSTANCE.isConnected() ? 0xFF7FBF7F : 0xFFFF9A6A, true);
        if (!notesTab && status != null) {
            g.centeredText(font, Component.literal(status), cx, TOP + 10, 0xFFB8B8B8);
        }
        if (notesTab && NotesStore.all().isEmpty()) {
            g.centeredText(font, Component.literal("No pinned notes in this world. Say \"pin that\" after an answer."),
                    cx, TOP + 10, 0xFFB8B8B8);
        }
        for (int i = 0; i < rowsFit(); i++) {
            int idx = scroll + i;
            if (idx >= count()) {
                break;
            }
            int y = TOP + i * ROW_H;
            g.fill(left - 4, y - 2, right + 2, y + ROW_H - 4, 0x60000000);
            if (notesTab) {
                NotesStore.Note n = NotesStore.all().get(NotesStore.all().size() - 1 - idx);
                drawWrapped(g, n.text(), left, y + 2, textW, 4, 0xFFF0F0E0);
            } else {
                Item it = items.get(idx);
                String mark = it.rating() == null ? "" : it.rating() > 0 ? "  [rated good]" : "  [rated wrong]";
                g.text(font, Component.literal(font.plainSubstrByWidth(it.q(), textW) + mark), left, y + 2, 0xFFFFD966, true);
                drawWrapped(g, it.a(), left, y + 13, textW, 3, 0xFFE0E0E0);
            }
        }
        if (count() > rowsFit()) {
            g.text(font, Component.literal((scroll + 1) + "-" + Math.min(count(), scroll + rowsFit()) + " of " + count()),
                    right - 60, height - 20, 0xFF909090, true);
        }
    }

    private void drawWrapped(GuiGraphicsExtractor g, String text, int x, int y, int w, int maxLines, int color) {
        List<FormattedCharSequence> lines = font.split(Component.literal(text), w);
        for (int i = 0; i < Math.min(maxLines, lines.size()); i++) {
            g.text(font, lines.get(i), x, y + i * 10, color, true);
        }
    }

    @Override
    public boolean isPauseScreen() {
        return false;
    }
}
