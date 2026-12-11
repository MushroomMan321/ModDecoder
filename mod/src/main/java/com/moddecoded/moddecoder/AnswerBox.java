package com.moddecoded.moddecoder;

import java.util.ArrayList;
import java.util.List;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.network.chat.Component;
import net.minecraft.util.FormattedCharSequence;

/**
 * The answer box: word-wrapped, semi-transparent, top centre by default. State comes from the app over
 * {@link AppLink} (any thread); drawing happens on the render thread. Also shows short hints ("app not connected",
 * "Rated: good answer").
 */
final class AnswerBox {
    private static final int HEADER = 0xFFFFD966;
    private static final int QUESTION = 0xFFB8B8B8;
    private static final int ANSWER = 0xFFFFFFFF;
    private static final int STATUS = 0xFF8FB8D8;
    private static final int HINT = 0xFFFF9A6A;
    private static final int BG = 0x101014;
    private static final long HINT_MILLIS = 4000;

    record State(String state, String q, String a, String status, String qid, long at) {}

    private static volatile State current;  // null = hidden
    private static volatile State lastAnswer;  // the last answer shown (what the pin and rate keys act on)
    private static volatile String hint;
    private static volatile int hintColor;
    private static volatile long hintUntil;
    private static volatile long hintAt;

    private AnswerBox() {}

    static void update(String state, String q, String a, String status, String qid) {
        switch (state) {
            case "listening", "thinking", "answer" -> {
                State s = new State(state, q, a, status, qid, System.currentTimeMillis());
                current = s;
                if ("answer".equals(state) && !a.isBlank()) {
                    lastAnswer = s;
                }
            }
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

    static State lastAnswer() {
        return lastAnswer;
    }

    static boolean visible() {
        return current != null;
    }

    static void showNotConnectedHint() {
        showHint("ModDecoder: app not connected", HINT);
    }

    static void showHint(String text, int color) {
        hint = text;
        hintColor = color;
        hintAt = System.currentTimeMillis();
        hintUntil = hintAt + HINT_MILLIS;
    }

    /** Draws the box (or a hint) and returns where, or null. */
    static Hud.Rect render(GuiGraphicsExtractor g, Font font) {
        State s = current;
        int answerSeconds = ModDecoderConfig.answerSeconds();
        if (s != null && "answer".equals(s.state()) && answerSeconds > 0
                && System.currentTimeMillis() - s.at() > answerSeconds * 1000L) {
            current = null; // an answer goes away by itself (the app sends no hide after it)
            s = null;
        }
        // a hint newer than the box's content (e.g. "You need a Decoder Headset" over the last answer) wins
        boolean hintNewer = System.currentTimeMillis() < hintUntil && hint != null && (s == null || hintAt >= s.at());
        if (s == null || hintNewer) {
            if (hintNewer) {
                List<Hud.Line> l = List.of(new Hud.Line(Component.literal(hint).getVisualOrderText(), hintColor));
                return draw(g, font, l, 200);
            }
            return null;
        }
        if (!ModDecoderConfig.get(ModDecoderConfig.SHOW_ANSWER_BOX)) {
            return null;
        }
        int maxWidth = Math.max(80, g.guiWidth() * ModDecoderConfig.boxWidthPercent() / 100) - 2 * Hud.PAD;
        List<Hud.Line> lines = new ArrayList<>();
        switch (s.state()) {
            case "listening" -> {
                add(lines, font, "Listening...", maxWidth, HEADER);
                add(lines, font, s.q(), maxWidth, QUESTION);
            }
            case "thinking" -> {
                boolean st = s.status() != null && !s.status().isBlank();
                add(lines, font, st ? s.status() : "Thinking...", maxWidth, HEADER); // "Checking recipes... 12 s"
                add(lines, font, s.q(), maxWidth, QUESTION);
            }
            default -> {
                add(lines, font, s.q(), maxWidth, QUESTION);
                List<Hud.Line> answer = new ArrayList<>();
                add(answer, font, s.a(), maxWidth, ANSWER);
                // Keep the box on screen: a long answer shows its latest lines (it streams in at the end).
                int room = Math.max(3, (g.guiHeight() / 2) / (font.lineHeight + 1) - lines.size());
                if (answer.size() > room) {
                    answer = new ArrayList<>(answer.subList(answer.size() - room + 1, answer.size()));
                    answer.addFirst(new Hud.Line(Component.literal("...").getVisualOrderText(), ANSWER));
                }
                lines.addAll(answer);
            }
        }
        if ("answer".equals(s.state()) && s.status() != null && !s.status().isBlank()) {
            add(lines, font, s.status(), maxWidth, STATUS); // a tool call after "Let me check the recipes."
        }
        return lines.isEmpty() ? null : draw(g, font, lines, ModDecoderConfig.alpha(ModDecoderConfig.BOX_OPACITY));
    }

    private static Hud.Rect draw(GuiGraphicsExtractor g, Font font, List<Hud.Line> lines, int bgAlpha) {
        int w = Hud.width(font, lines);
        int h = Hud.height(font, lines.size());
        int x = switch (ModDecoderConfig.get(ModDecoderConfig.BOX_POSITION)) {
            case TOP_LEFT -> Hud.MARGIN;
            case TOP_RIGHT -> g.guiWidth() - w - Hud.MARGIN;
            default -> (g.guiWidth() - w) / 2;
        };
        Hud.Rect r = new Hud.Rect(x, Hud.MARGIN, w, h);
        Hud.drawPanel(g, font, r, lines, Hud.argb(bgAlpha, BG), Hud.argb(bgAlpha * 96 / 255, 0xFFFFFF));
        return r;
    }

    private static void add(List<Hud.Line> out, Font font, String text, int maxWidth, int color) {
        if (text == null || text.isBlank()) {
            return;
        }
        for (FormattedCharSequence seq : font.split(Component.literal(text.strip()), maxWidth)) {
            out.add(new Hud.Line(seq, color));
        }
    }
}
