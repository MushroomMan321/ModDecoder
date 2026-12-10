package com.moddecoded.moddecoder;

import net.minecraft.client.gui.GuiGraphicsExtractor;
import net.minecraft.client.gui.components.Button;
import net.minecraft.client.gui.components.EditBox;
import net.minecraft.client.gui.screens.Screen;
import net.minecraft.client.input.KeyEvent;
import net.minecraft.network.chat.Component;
import org.lwjgl.glfw.GLFW;

/** Type a question instead of saying it: Enter (or Ask) sends {"type":"ask","text":...} to the app. */
final class AskScreen extends Screen {
    private EditBox box;

    AskScreen() {
        super(Component.literal("Ask ModDecoder"));
    }

    @Override
    protected void init() {
        int w = Math.min(320, width - 40);
        int x = (width - w) / 2;
        int y = height / 2 - 20;
        box = new EditBox(font, x, y, w, 20, Component.literal("Question"));
        box.setMaxLength(300);
        box.setHint(Component.literal("e.g. what do I need to make a piston?"));
        addRenderableWidget(box);
        addRenderableWidget(Button.builder(Component.literal("Ask"), b -> send()).bounds(x + w - 100, y + 26, 48, 20).build());
        addRenderableWidget(Button.builder(Component.literal("Cancel"), b -> onClose()).bounds(x + w - 48, y + 26, 48, 20).build());
        setInitialFocus(box);
    }

    private void send() {
        String text = box.getValue().strip();
        onClose();
        if (!text.isEmpty()) {
            ModDecoderClient.ask(text);
        }
    }

    @Override
    public boolean keyPressed(KeyEvent event) {
        if (event.key() == GLFW.GLFW_KEY_ENTER || event.key() == GLFW.GLFW_KEY_KP_ENTER) {
            send();
            return true;
        }
        return super.keyPressed(event);
    }

    @Override
    public void extractRenderState(GuiGraphicsExtractor g, int mouseX, int mouseY, float a) {
        super.extractRenderState(g, mouseX, mouseY, a);
        g.centeredText(font, title, width / 2, height / 2 - 36, 0xFFFFFFFF);
        if (!AppLink.INSTANCE.isConnected()) {
            g.centeredText(font, Component.literal("The ModDecoder app is not connected"), width / 2, height / 2 + 54, 0xFFFF9A6A);
        }
    }

    @Override
    public boolean isPauseScreen() {
        return false;
    }
}
