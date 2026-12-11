package com.moddecoded.moddecoder;

import com.google.gson.JsonArray;
import com.mojang.logging.LogUtils;
import net.minecraft.commands.Commands;
import net.minecraft.commands.arguments.IdentifierArgument;
import net.minecraft.core.registries.BuiltInRegistries;
import net.minecraft.network.chat.Component;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.Items;
import net.neoforged.neoforge.event.RegisterCommandsEvent;
import net.minecraft.core.component.DataComponents;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.world.entity.EquipmentSlot;
import net.minecraft.world.item.CreativeModeTabs;
import net.minecraft.world.item.equipment.EquipmentAsset;
import net.minecraft.world.item.equipment.EquipmentAssets;
import net.minecraft.world.item.equipment.Equippable;
import net.minecraft.sounds.SoundEvents;
import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.ModContainer;
import net.neoforged.fml.common.Mod;
import net.neoforged.fml.config.ModConfig;
import net.neoforged.fml.event.config.ModConfigEvent;
import net.neoforged.neoforge.common.NeoForge;
import net.neoforged.neoforge.event.BuildCreativeModeTabContentsEvent;
import net.neoforged.neoforge.event.entity.player.PlayerEvent;
import net.neoforged.neoforge.network.PacketDistributor;
import net.neoforged.neoforge.network.event.RegisterPayloadHandlersEvent;
import net.neoforged.neoforge.registries.DeferredItem;
import net.neoforged.neoforge.registries.DeferredRegister;
import net.neoforged.neoforge.server.ServerLifecycleHooks;
import org.slf4j.Logger;

/**
 * ModDecoder, the common half: loaded on both sides, including dedicated servers.
 *
 * <p>Registers the optional Decoder Headset, the server config ({@code config/moddecoder-server.toml}; a copy in a
 * world's {@code serverconfig/} folder overrides it for that world) and the {@code moddecoder:rules} payload that tells clients whether this server requires the headset. Everything
 * else (keys, HUD, the app link) is client only, in {@link ModDecoderClient}.
 */
@Mod(ModDecoder.MODID)
public final class ModDecoder {
    public static final String MODID = "moddecoder";
    public static final Logger LOGGER = LogUtils.getLogger();

    private static final DeferredRegister.Items ITEMS = DeferredRegister.createItems(MODID);

    /** What the worn headset looks like: assets/moddecoder/equipment/decoder_headset.json. */
    public static final ResourceKey<EquipmentAsset> HEADSET_ASSET = ResourceKey.create(
            EquipmentAssets.ROOT_ID, Identifier.fromNamespaceAndPath(MODID, "decoder_headset"));

    public static final DeferredItem<DecoderHeadsetItem> DECODER_HEADSET = ITEMS.registerItem("decoder_headset",
            DecoderHeadsetItem::new, p -> p.stacksTo(1).component(
                    DataComponents.EQUIPPABLE,
                    Equippable.builder(EquipmentSlot.HEAD)
                            .setEquipSound(SoundEvents.ARMOR_EQUIP_GENERIC)
                            .setAsset(HEADSET_ASSET)
                            .setDamageOnHurt(false)
                            .build()));

    public ModDecoder(IEventBus modBus, ModContainer container) {
        ITEMS.register(modBus);
        container.registerConfig(ModConfig.Type.SERVER, HeadsetRules.SPEC);
        modBus.addListener(ModDecoder::onRegisterPayloads);
        modBus.addListener(ModDecoder::onCreativeTabs);
        modBus.addListener(ModDecoder::onConfigLoad);
        modBus.addListener(ModDecoder::onConfigReload);
        NeoForge.EVENT_BUS.addListener(ModDecoder::onLogin);
        NeoForge.EVENT_BUS.addListener(ModDecoder::onRegisterCommands);
    }

    private static void onRegisterPayloads(RegisterPayloadHandlersEvent event) {
        // optional: clients or servers without ModDecoder can still connect; the client handler is registered in
        // ModDecoderClient (RegisterClientPayloadHandlersEvent), so this class stays free of client code
        var registrar = event.registrar("1").optional();
        registrar.playToClient(RulesPayload.TYPE, RulesPayload.CODEC);
        // recipe lookups for clients without a recipe viewer (see RecipesPayloads)
        registrar.playToServer(RecipesPayloads.Request.TYPE, RecipesPayloads.Request.CODEC, RecipesPayloads::onRequest);
        registrar.playToClient(RecipesPayloads.Reply.TYPE, RecipesPayloads.Reply.CODEC);
    }

    /**
     * {@code /moddecoder_recipes <item>} (operators): what the no-viewer fallback answers for an item, straight from
     * this server's RecipeManager. For pack makers checking a recipe override, and for testing without a client.
     */
    private static void onRegisterCommands(RegisterCommandsEvent event) {
        event.getDispatcher().register(Commands.literal("moddecoder_recipes")
                .requires(Commands.hasPermission(Commands.LEVEL_GAMEMASTERS))
                .then(Commands.argument("item", IdentifierArgument.id()).executes(c -> {
                    Identifier id = IdentifierArgument.getId(c, "item");
                    Item item = BuiltInRegistries.ITEM.getOptional(id).orElse(null);
                    if (item == null || item == Items.AIR) {
                        c.getSource().sendFailure(Component.literal("Unknown item " + id));
                        return 0;
                    }
                    JsonArray recipes = VanillaRecipes.recipesFor(c.getSource().getServer(), item, 10);
                    c.getSource().sendSuccess(() -> Component.literal(recipes.toString()), false);
                    return recipes.size();
                })));
    }

    private static void onCreativeTabs(BuildCreativeModeTabContentsEvent event) {
        if (event.getTabKey() == CreativeModeTabs.TOOLS_AND_UTILITIES) {
            event.accept(DECODER_HEADSET.get());
        }
    }

    private static void onLogin(PlayerEvent.PlayerLoggedInEvent event) {
        if (event.getEntity() instanceof ServerPlayer player) {
            sendRules(player);
        }
    }

    private static void onConfigLoad(ModConfigEvent.Loading event) {
        if (event.getConfig().getSpec() == HeadsetRules.SPEC) {
            LOGGER.info("ModDecoder: server rules: requireHeadset={}, headsetSlot={} (from {})",
                    HeadsetRules.REQUIRE_HEADSET.get(), HeadsetRules.configuredSlot().id(),
                    event.getConfig().getFullPath());
        }
    }

    private static void onConfigReload(ModConfigEvent.Reloading event) {
        if (event.getConfig().getSpec() != HeadsetRules.SPEC) {
            return;
        }
        MinecraftServer server = ServerLifecycleHooks.getCurrentServer();
        if (server != null) {
            server.execute(() -> {
                LOGGER.info("ModDecoder: server config reloaded: requireHeadset={}, headsetSlot={}",
                        HeadsetRules.REQUIRE_HEADSET.get(), HeadsetRules.configuredSlot().id());
                server.getPlayerList().getPlayers().forEach(ModDecoder::sendRules);
            });
        }
    }

    static void sendRules(ServerPlayer player) {
        RulesPayload payload = RulesPayload.current();
        if (player.connection.hasChannel(payload)) { // a client without ModDecoder doesn't know the payload
            PacketDistributor.sendToPlayer(player, payload);
        }
    }
}
