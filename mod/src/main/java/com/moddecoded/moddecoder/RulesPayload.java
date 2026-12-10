package com.moddecoded.moddecoder;

import io.netty.buffer.ByteBuf;
import net.minecraft.network.codec.ByteBufCodecs;
import net.minecraft.network.codec.StreamCodec;
import net.minecraft.network.protocol.common.custom.CustomPacketPayload;
import net.minecraft.resources.Identifier;

/** Server to client: does this server require the Decoder Headset, and where must it be ("any" or "head"). */
public record RulesPayload(boolean requireHeadset, String headsetSlot) implements CustomPacketPayload {
    public static final Type<RulesPayload> TYPE =
            new Type<>(Identifier.fromNamespaceAndPath(ModDecoder.MODID, "rules"));
    public static final StreamCodec<ByteBuf, RulesPayload> CODEC = StreamCodec.composite(
            ByteBufCodecs.BOOL, RulesPayload::requireHeadset,
            ByteBufCodecs.stringUtf8(16), RulesPayload::headsetSlot,
            RulesPayload::new);

    static RulesPayload current() {
        return new RulesPayload(HeadsetRules.REQUIRE_HEADSET.get(), HeadsetRules.configuredSlot().id());
    }

    @Override
    public Type<RulesPayload> type() {
        return TYPE;
    }
}
