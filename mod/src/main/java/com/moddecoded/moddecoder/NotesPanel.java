package com.moddecoded.moddecoder;

import java.util.ArrayList;
import java.util.List;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.network.chat.Component;
import net.minecraft.util.FormattedCharSequence;

/** Pinned notes, small and see-through, in their corner (newest last; long notes cut to 4 lines). */
final class NotesPanel {
    private static final int MAX_LINES_PER_NOTE = 4;
    private static final int MAX_SHOWN = 5;

    private NotesPanel() {}

    static Hud.Rect render(GuiGraphicsExtractor g, Font font, List<Hud.Rect> used) {
        List<NotesStore.Note> notes = NotesStore.all();
        if (notes.isEmpty() || !ModDecoderConfig.get(ModDecoderConfig.SHOW_NOTES)) {
            return null;
        }
        int alpha = ModDecoderConfig.alpha(ModDecoderConfig.NOTES_OPACITY);
        int text = Hud.argb(Math.max(40, alpha + 60), 0xF0F0E0);
        int maxW = Hud.maxPanelWidth(g) - 2 * Hud.PAD;
        List<Hud.Line> lines = new ArrayList<>();
        for (NotesStore.Note n : notes.subList(Math.max(0, notes.size() - MAX_SHOWN), notes.size())) {
            List<FormattedCharSequence> split = new ArrayList<>();
            for (String para : n.text().split("\n")) {
                split.addAll(font.split(Component.literal(para), maxW - 8));
            }
            for (int i = 0; i < Math.min(split.size(), MAX_LINES_PER_NOTE); i++) {
                boolean cut = i == MAX_LINES_PER_NOTE - 1 && split.size() > MAX_LINES_PER_NOTE;
                FormattedCharSequence seq = cut
                        ? Component.literal(font.plainSubstrByWidth(asString(split.get(i)), maxW - 20) + "...").getVisualOrderText()
                        : split.get(i);
                lines.add(new Hud.Line(i == 0 ? prefix("• ", seq) : prefix("  ", seq), text));
            }
        }
        if (lines.isEmpty()) {
            return null;
        }
        int w = Hud.width(font, lines);
        int h = Hud.height(font, lines.size());
        Hud.Rect r = Hud.place(ModDecoderConfig.get(ModDecoderConfig.NOTES_CORNER), w, h, g, used);
        Hud.drawPanel(g, font, r, lines, Hud.argb(alpha * 2 / 3, 0x101010), Hud.argb(alpha / 3, 0xC8C890));
        return r;
    }

    private static FormattedCharSequence prefix(String p, FormattedCharSequence seq) {
        return FormattedCharSequence.composite(Component.literal(p).getVisualOrderText(), seq);
    }

    static String asString(FormattedCharSequence seq) {
        StringBuilder sb = new StringBuilder();
        seq.accept((index, style, cp) -> {
            sb.appendCodePoint(cp);
            return true;
        });
        return sb.toString();
    }
}
