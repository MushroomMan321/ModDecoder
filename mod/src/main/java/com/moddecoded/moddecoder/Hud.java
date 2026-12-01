package com.moddecoded.moddecoder;

import java.util.ArrayList;
import java.util.List;
import net.minecraft.client.DeltaTracker;
import net.minecraft.client.Minecraft;
import net.minecraft.client.gui.Font;
import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.util.FormattedCharSequence;

/**
 * The one HUD layer: the answer box, then the checklist panel, then pinned notes, each kept clear of the ones
 * already drawn (a panel sharing a corner stacks below / above the other). Corner panels stay narrow (at most ~28%
 * of the screen), so with the answer box at the top centre (at most 40% wide) they never meet; the bottom corners
 * sit above the hotbar row, and the top-right corner moves down while status effect icons are shown there.
 */
final class Hud {
    static final int MARGIN = 4;
    static final int PAD = 4;

    record Line(FormattedCharSequence text, int color) {}

    record Rect(int x, int y, int w, int h) {
        boolean intersects(Rect o) {
            return x < o.x + o.w && o.x < x + w && y < o.y + o.h && o.y < y + h;
        }

        boolean contains(double px, double py) {
            return px >= x && px < x + w && py >= y && py < y + h;
        }
    }

    private Hud() {}

    static void render(GuiGraphicsExtractor g, DeltaTracker delta) {
        Minecraft mc = Minecraft.getInstance();
        Font font = mc.font;
        List<Rect> used = new ArrayList<>();
        Rect box = AnswerBox.render(g, font);
        if (box != null) {
            used.add(box);
        }
        if (mc.screen == null) { // with a container screen open, the screen-render hook draws it on top instead
            ChecklistPanel.render(g, font, used);
        }
        NotesPanel.render(g, font, used);
    }

    static int maxPanelWidth(GuiGraphicsExtractor g) {
        return Math.max(90, Math.min(200, (int) (g.guiWidth() * 0.28)));
    }

    /** Where a w x h panel goes in this corner, clear of the rects already used (which it is then added to). */
    static Rect place(ModDecoderConfig.Corner corner, int w, int h, GuiGraphicsExtractor g, List<Rect> used) {
        Minecraft mc = Minecraft.getInstance();
        int W = g.guiWidth();
        int H = g.guiHeight();
        boolean left = corner == ModDecoderConfig.Corner.TOP_LEFT || corner == ModDecoderConfig.Corner.BOTTOM_LEFT;
        boolean top = corner == ModDecoderConfig.Corner.TOP_LEFT || corner == ModDecoderConfig.Corner.TOP_RIGHT;
        int x = left ? MARGIN : W - w - MARGIN;
        int y;
        if (top) {
            y = MARGIN;
            if (!left && mc.player != null && !mc.player.getActiveEffects().isEmpty() && mc.screen == null) {
                y += 52; // two rows of effect icons
            }
        } else {
            y = H - h - MARGIN - 40; // above the hotbar / chat input row
        }
        Rect r = new Rect(x, y, w, h);
        for (int guard = 0; guard < 8; guard++) {
            Rect hit = null;
            for (Rect u : used) {
                if (u.intersects(r)) {
                    hit = u;
                    break;
                }
            }
            if (hit == null) {
                break;
            }
            r = new Rect(x, top ? hit.y() + hit.h() + 2 : hit.y() - h - 2, w, h);
        }
        used.add(r);
        return r;
    }

    static void drawPanel(GuiGraphicsExtractor g, Font font, Rect r, List<Line> lines, int bgArgb, int borderArgb) {
        g.fill(r.x(), r.y(), r.x() + r.w(), r.y() + r.h(), bgArgb);
        if ((borderArgb >>> 24) != 0) {
            g.outline(r.x(), r.y(), r.w(), r.h(), borderArgb);
        }
        int ty = r.y() + PAD;
        for (Line l : lines) {
            g.text(font, l.text(), r.x() + PAD, ty, l.color(), true);
            ty += font.lineHeight + 1;
        }
    }

    static int height(Font font, int lines) {
        return lines * (font.lineHeight + 1) - 1 + 2 * PAD;
    }

    static int width(Font font, List<Line> lines) {
        int w = 0;
        for (Line l : lines) {
            w = Math.max(w, font.width(l.text()));
        }
        return w + 2 * PAD;
    }

    /** ARGB with this alpha (0-255) on an RGB colour. */
    static int argb(int alpha, int rgb) {
        return (Math.max(0, Math.min(255, alpha)) << 24) | (rgb & 0xFFFFFF);
    }
}
