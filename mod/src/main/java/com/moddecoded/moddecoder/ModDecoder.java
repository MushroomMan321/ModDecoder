package com.moddecoded.moddecoder;

import com.google.gson.JsonObject;
import com.mojang.blaze3d.platform.InputConstants;
import com.mojang.logging.LogUtils;
import net.minecraft.client.KeyMapping;
import net.minecraft.client.Minecraft;
import net.minecraft.resources.Identifier;
import net.neoforged.api.distmarker.Dist;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.ModContainer;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.config.ModConfig;
import net.neoforged.fml.event.config.ModConfigEvent;
import net.neoforged.fml.event.lifecycle.FMLClientSetupEvent;
import net.neoforged.neoforge.client.event.ClientTickEvent;
import net.neoforged.neoforge.client.event.RegisterGuiLayersEvent;
import net.neoforged.neoforge.client.event.RegisterKeyMappingsEvent;
import net.neoforged.neoforge.client.gui.ConfigurationScreen;
import net.neoforged.neoforge.client.gui.IConfigScreenFactory;
import net.neoforged.neoforge.client.gui.VanillaGuiLayers;
import net.neoforged.neoforge.client.settings.KeyConflictContext;
import net.neoforged.neoforge.common.NeoForge;
import org.slf4j.Logger;

/**
 * ModDecoder: the in-game half of the ModDecoder voice co-pilot.
 *
 * <p>Client only ({@code dist = Dist.CLIENT}): on a dedicated server this class is never loaded, so the mod does
 * nothing there. It registers no network payloads, so servers don't need it either.
 */
@Mod(value = ModDecoder.MODID, dist = Dist.CLIENT)
public final class ModDecoder {
    public static final String MODID = "moddecoder";
    public static final Logger LOGGER = LogUtils.getLogger();

    static final KeyMapping.Category CATEGORY =
            new KeyMapping.Category(Identifier.fromNamespaceAndPath(MODID, "main"));

    /** Push-to-talk, made in the register event. IN_GAME: only active while no screen (chat, menus) is open. */
    private static KeyMapping pushToTalk;

    private static boolean pttDown;

    public ModDecoder(IEventBus modBus, ModContainer container) {
        container.registerConfig(ModConfig.Type.CLIENT, ModDecoderConfig.SPEC);
        container.registerExtensionPoint(IConfigScreenFactory.class, ConfigurationScreen::new);

        modBus.addListener(ModDecoder::onRegisterKeys);
        modBus.addListener(ModDecoder::onRegisterLayers);
        modBus.addListener(ModDecoder::onClientSetup);
        modBus.addListener(ModDecoder::onConfigReload);
        NeoForge.EVENT_BUS.addListener(ModDecoder::onClientTick);
    }

    private static void onRegisterKeys(RegisterKeyMappingsEvent event) {
        pushToTalk = new KeyMapping("key.moddecoder.push_to_talk", KeyConflictContext.IN_GAME,
                InputConstants.Type.KEYSYM, InputConstants.KEY_HOME, CATEGORY);
        event.registerCategory(CATEGORY);
        event.register(pushToTalk);
    }

    private static void onRegisterLayers(RegisterGuiLayersEvent event) {
        event.registerAbove(VanillaGuiLayers.CHAT, Identifier.fromNamespaceAndPath(MODID, "answer_box"),
                AnswerBox::render);
    }

    private static void onClientSetup(FMLClientSetupEvent event) {
        AppLink.INSTANCE.start();
    }

    private static void onConfigReload(ModConfigEvent.Reloading event) {
        if (event.getConfig().getSpec() == ModDecoderConfig.SPEC) {
            AppLink.INSTANCE.reconnect(); // the app URL may have changed
        }
    }

    private static void onClientTick(ClientTickEvent.Post event) {
        Minecraft mc = Minecraft.getInstance();
        InventoryWatcher.tick(mc);
        boolean down = pushToTalk != null && mc.screen == null && pushToTalk.isDown();
        if (down == pttDown) {
            return;
        }
        pttDown = down;
        if (AppLink.INSTANCE.isConnected()) {
            if (down) {
                JsonObject state = StateSnapshot.build(mc); // what they're looking at, at the moment they ask
                state.addProperty("reason", "ptt");
                AppLink.INSTANCE.send(state);
            }
            AppLink.INSTANCE.sendPtt(down);
        } else if (down) {
            AnswerBox.showNotConnectedHint();
        }
    }
}
