package com.moddecoded.moddecoder;

import java.util.function.Consumer;
import net.minecraft.ChatFormatting;
import net.minecraft.network.chat.Component;
import net.minecraft.world.item.Item;
import net.minecraft.world.item.ItemStack;
import net.minecraft.world.item.TooltipFlag;
import net.minecraft.world.item.component.TooltipDisplay;

/** The Decoder Headset: optional unless the server's config requires it (see {@link HeadsetRules}). */
public class DecoderHeadsetItem extends Item {
    public DecoderHeadsetItem(Properties properties) {
        super(properties);
    }

    @Override
    public void appendHoverText(ItemStack stack, TooltipContext context, TooltipDisplay display,
            Consumer<Component> tooltip, TooltipFlag flag) {
        tooltip.accept(Component.translatable("item.moddecoder.decoder_headset.tooltip")
                .withStyle(ChatFormatting.GRAY));
        // the client's view of the server it's on (only tooltips read this, and they're drawn on the client)
        String key;
        if (!HeadsetRules.Client.required()) {
            key = "item.moddecoder.decoder_headset.not_required";
        } else if (HeadsetRules.Client.slot() == HeadsetRules.Slot.HEAD) {
            key = "item.moddecoder.decoder_headset.required_worn";
        } else {
            key = "item.moddecoder.decoder_headset.required";
        }
        tooltip.accept(Component.translatable(key).withStyle(HeadsetRules.Client.required()
                ? ChatFormatting.GOLD : ChatFormatting.DARK_GRAY));
    }
}
