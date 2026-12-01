package com.moddecoded.moddecoder;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import net.minecraft.core.Holder;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.core.registries.Registries;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.network.chat.Component;
import net.minecraft.resources.Identifier;
import net.minecraft.tags.TagKey;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;

/**
 * The co-pilot's checklist (sent by the app as {"type":"checklist","data":{title, items:[{text, done, need, have}],
 * visible}}): steps with ticks and counts ("Steel Ingot 87/140"), or collapsed to one line ("Turbine 3/9").
 * With a container screen open (the mouse is free) it is drawn on top of the screen: clicking the title collapses or
 * expands it, clicking a step that needs an item opens JEI's recipes for it (only with JEI installed).
 */
final class ChecklistPanel {
    private static final int TITLE = 0xFFFFD966;
    private static final int TODO = 0xFFFFFFFF;
    private static final int DONE = 0xFF7FBF7F;
    private static final int COUNT = 0xFFB8B8B8;
    private static final int BG = 0x101014;

    private record Row(Hud.Rect rect, String item) {}

    private static volatile JsonObject data;
    private static Hud.Rect titleRect;          // render thread only: where things were drawn (for clicks)
    private static List<Row> rows = List.of();

    private ChecklistPanel() {}

    static void update(JsonObject d) {
        data = d;
    }

    static Hud.Rect render(GuiGraphicsExtractor g, Font font, List<Hud.Rect> used) {
        titleRect = null;
        rows = List.of();
        JsonObject d = data;
        if (d == null || !ModDecoderConfig.get(ModDecoderConfig.SHOW_CHECKLIST)
                || (d.has("visible") && !d.get("visible").getAsBoolean()) || !d.has("items")) {
            return null;
        }
        List<JsonObject> items = new ArrayList<>();
        for (JsonElement e : d.getAsJsonArray("items")) {
            if (e.isJsonObject()) {
                items.add(e.getAsJsonObject());
            }
        }
        if (items.isEmpty()) {
            return null;
        }
        int done = (int) items.stream().filter(i -> i.has("done") && i.get("done").getAsBoolean()).count();
        String title = d.has("title") ? d.get("title").getAsString() : "Checklist";
        boolean collapsed = ModDecoderConfig.get(ModDecoderConfig.CHECKLIST_COLLAPSED);
        int maxW = Hud.maxPanelWidth(g) - 2 * Hud.PAD;

        List<Hud.Line> lines = new ArrayList<>();
        List<String> rowItems = new ArrayList<>();
        lines.add(line(font, (collapsed ? "▸ " : "▾ ") + title + "  " + done + "/" + items.size(), maxW, TITLE));
        rowItems.add(null);
        if (!collapsed) {
            for (JsonObject it : items) {
                boolean ok = it.has("done") && it.get("done").getAsBoolean();
                String text = (ok ? "✔ " : "☐ ") + (it.has("text") ? it.get("text").getAsString() : "");
                lines.add(line(font, text, maxW, ok ? DONE : TODO));
                rowItems.add(firstItem(it));
                String counts = ok ? null : counts(it);
                if (counts != null) {
                    lines.add(line(font, "   " + counts, maxW, COUNT));
                    rowItems.add(firstItem(it));
                }
            }
        }
        int w = Hud.width(font, lines);
        int h = Hud.height(font, lines.size());
        Hud.Rect r = Hud.place(ModDecoderConfig.get(ModDecoderConfig.CHECKLIST_CORNER), w, h, g, used);
        Hud.drawPanel(g, font, r, lines, Hud.argb(ModDecoderConfig.alpha(ModDecoderConfig.BOX_OPACITY), BG), 0);
        List<Row> rs = new ArrayList<>();
        int step = font.lineHeight + 1;
        for (int i = 0; i < lines.size(); i++) {
            Hud.Rect rr = new Hud.Rect(r.x(), r.y() + Hud.PAD + i * step - 1, r.w(), step);
            if (i == 0) {
                titleRect = rr;
            } else {
                rs.add(new Row(rr, rowItems.get(i)));
            }
        }
        rows = rs;
        return r;
    }

    /** A click on the panel while a screen is open; true if it was ours. */
    static boolean click(double x, double y) {
        if (titleRect != null && titleRect.contains(x, y)) {
            toggleCollapsed();
            return true;
        }
        for (Row row : rows) {
            if (row.rect().contains(x, y)) {
                if (row.item() != null) {
                    Item item = BuiltInRegistries.ITEM.getOptional(Identifier.tryParse(row.item())).orElse(null);
                    if (item != null && !RecipeService.showRecipes(new ItemStack(item))) {
                        AnswerBox.showHint("Install JEI to open recipes from the checklist", 0xFFB8B8B8);
                    }
                }
                return true;
            }
        }
        return false;
    }

    static void toggleCollapsed() {
        ModDecoderConfig.set(ModDecoderConfig.CHECKLIST_COLLAPSED, !ModDecoderConfig.get(ModDecoderConfig.CHECKLIST_COLLAPSED));
    }

    private static Hud.Line line(Font font, String text, int maxW, int color) {
        String s = font.width(text) > maxW ? font.plainSubstrByWidth(text, maxW - font.width("...")) + "..." : text;
        return new Hud.Line(Component.literal(s).getVisualOrderText(), color);
    }

    /** "Steel 87/140, Glass 3/12" from need {id or #tag: n} and have {id or #tag: n}. */
    private static String counts(JsonObject it) {
        if (!it.has("need") || !it.get("need").isJsonObject()) {
            return null;
        }
        JsonObject need = it.getAsJsonObject("need");
        JsonObject have = it.has("have") && it.get("have").isJsonObject() ? it.getAsJsonObject("have") : new JsonObject();
        List<String> parts = new ArrayList<>();
        for (Map.Entry<String, JsonElement> e : need.entrySet()) {
            int n = e.getValue().getAsInt();
            int h = have.has(e.getKey()) ? have.get(e.getKey()).getAsInt() : 0;
            parts.add(need.size() == 1 ? h + "/" + n : label(e.getKey()) + " " + h + "/" + n);
        }
        return String.join(", ", parts);
    }

    private static String label(String key) {
        if (key.startsWith("#")) {
            String path = key.substring(key.lastIndexOf('/') + 1);
            path = path.substring(path.indexOf(':') + 1);
            return path.substring(0, 1).toUpperCase(Locale.ROOT) + path.substring(1).replace('_', ' ');
        }
        Identifier id = Identifier.tryParse(key);
        Item item = id == null ? null : BuiltInRegistries.ITEM.getOptional(id).orElse(null);
        return item != null ? new ItemStack(item).getHoverName().getString() : key;
    }

    /** The item a step is about: its first item id, or the first item of its first tag. */
    private static String firstItem(JsonObject it) {
        if (!it.has("need") || !it.get("need").isJsonObject()) {
            return null;
        }
        for (String key : it.getAsJsonObject("need").keySet()) {
            if (!key.startsWith("#")) {
                return key;
            }
        }
        for (String key : it.getAsJsonObject("need").keySet()) {
            Identifier id = Identifier.tryParse(key.substring(1));
            if (id != null) {
                for (Holder<Item> h : BuiltInRegistries.ITEM.getTagOrEmpty(TagKey.create(Registries.ITEM, id))) {
                    return BuiltInRegistries.ITEM.getKey(h.value()).toString();
                }
            }
        }
        return null;
    }
}
