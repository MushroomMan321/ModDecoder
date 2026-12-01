package com.moddecoded.moddecoder;

import java.util.ArrayList;
import java.util.List;
import net.minecraft.client.DeltaTracker;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.network.chat.Component;
import net.minecraft.util.FormattedCharSequence;

/**
 * The answer box on the HUD: top centre, word-wrapped, semi-transparent. State comes from the app over
 * {@link AppLink} (any thread); drawing happens on the render thread.
 */
final class AnswerBox {
    private static final int PAD = 5;
    private static final int TOP = 4;
    private static final int BACKGROUND = 0xB0101014;
    private static final int BORDER = 0x60FFFFFF;
    private static final int HEADER = 0xFFFFD966;
    private static final int QUESTION = 0xFFB8B8B8;
    private static final int ANSWER = 0xFFFFFFFF;
    private static final int HINT = 0xFFFF9A6A;
    private static final long HINT_MILLIS = 4000;

    private record State(String state, String q, String a, long at) {}

    private static volatile State current;       // null = hidden
    private static volatile long hintUntil;

    private AnswerBox() {}

    static void update(String state, String q, String a) {
        switch (state) {
            case "listening", "thinking", "answer" -> current = new State(state, q, a, System.currentTimeMillis());
            case "hide" -> current = null;
            default -> { } // unknown states from a newer app: ignore
        }
        if (current != null) {
            hintUntil = 0;
        }
    }

    static void hide() {
        current = null;
    }

    static void showNotConnectedHint() {
        hintUntil = System.currentTimeMillis() + HINT_MILLIS;
    }

    static void render(GuiGraphicsExtractor g, DeltaTracker delta) {
        Minecraft mc = Minecraft.getInstance();
        Font font = mc.font;
        State s = current;
        int answerSeconds = ModDecoderConfig.answerSeconds();
        if (s != null && "answer".equals(s.state()) && answerSeconds > 0
                && System.currentTimeMillis() - s.at() > answerSeconds * 1000L) {
            current = null; // like the old overlay: an answer goes away by itself (the app sends no hide after it)
            s = null;
        }
        if (s == null) {
            if (System.currentTimeMillis() < hintUntil) {
                drawLines(g, font, List.of(new Line(
                        Component.literal("ModDecoder: app not connected").getVisualOrderText(), HINT)));
            }
            return;
        }

        int maxWidth = Math.max(80, g.guiWidth() * ModDecoderConfig.boxWidthPercent() / 100) - 2 * PAD;
        List<Line> lines = new ArrayList<>();
        switch (s.state()) {
            case "listening" -> {
                add(lines, font, "Listening...", maxWidth, HEADER);
                add(lines, font, s.q(), maxWidth, QUESTION);
            }
            case "thinking" -> {
                add(lines, font, "Thinking...", maxWidth, HEADER);
                add(lines, font, s.q(), maxWidth, QUESTION);
            }
            default -> {
                add(lines, font, s.q(), maxWidth, QUESTION);
                List<Line> answer = new ArrayList<>();
                add(answer, font, s.a(), maxWidth, ANSWER);
                // Keep the box on screen: a long answer shows its latest lines (it streams in at the end).
                int room = Math.max(3, (g.guiHeight() / 2) / (font.lineHeight + 1) - lines.size());
                if (answer.size() > room) {
                    answer = new ArrayList<>(answer.subList(answer.size() - room + 1, answer.size()));
                    answer.addFirst(new Line(Component.literal("...").getVisualOrderText(), ANSWER));
                }
                lines.addAll(answer);
            }
        }
        if (!lines.isEmpty()) {
            drawLines(g, font, lines);
        }
    }

    private record Line(FormattedCharSequence text, int color) {}

    private static void add(List<Line> out, Font font, String text, int maxWidth, int color) {
        if (text == null || text.isBlank()) {
            return;
        }
        for (FormattedCharSequence seq : font.split(Component.literal(text.strip()), maxWidth)) {
            out.add(new Line(seq, color));
        }
    }

    private static void drawLines(GuiGraphicsExtractor g, Font font, List<Line> lines) {
        int textWidth = 0;
        for (Line l : lines) {
            textWidth = Math.max(textWidth, font.width(l.text()));
        }
        int lineStep = font.lineHeight + 1;
        int w = textWidth + 2 * PAD;
        int h = lines.size() * lineStep - 1 + 2 * PAD;
        int x = (g.guiWidth() - w) / 2;
        int y = TOP;
        g.fill(x, y, x + w, y + h, BACKGROUND);
        g.outline(x, y, w, h, BORDER);
        int ty = y + PAD;
        for (Line l : lines) {
            g.text(font, l.text(), x + PAD, ty, l.color(), true);
            ty += lineStep;
        }
    }
}
