// /mdlook <player>: what the stream co-pilot (app/assist.py) gets about the world when the
// streamer asks a question. Read-only: it never changes a block, an item or a network.
// Reply (to RCON) is plain text lines, kept under ~3.5 KB:
//   player: position, dimension, facing, held item, open screen
//   looking at: the block, its state, its 6 neighbours, its block entity data (shortened)
//   ae2: for any AE2 device or cable: node online/powered/channels, then the whole network: controller state,
//        booting, power, channels used, crafting CPUs, craftable count, and devices by type with how many are
//        OFFLINE (no channel or no power) - the usual answer to "why isn't my autocrafting working".
//   inventory: what the player carries, most first (exact item ids, so a checklist can name them)
// /mdinv <player>: only the inventory, as "inv: id=count id=count" - the co-pilot's checklist polls it every few
// seconds to tick off "gather" steps by itself.
// Every section is wrapped in try/catch, so a renamed method in a pack update drops that line, not the command.
const $MdlBlockPos = Java.loadClass('net.minecraft.core.BlockPos')
const $MdlDirection = Java.loadClass('net.minecraft.core.Direction')
const $MdlComponent = Java.loadClass('net.minecraft.network.chat.Component')
const $MdlRegistries = Java.loadClass('net.minecraft.core.registries.BuiltInRegistries')

function mdlBlock(state) {
  // registry id + the state's properties: "ae2:pattern_provider[push_direction=all]". Modded blocks override
  // toString ("PatternProviderBlock[pattern_provider][push_direction=all]"), so take only the last [a=b] group.
  var id = String($MdlRegistries.BLOCK.getKey(state.getBlock()))
  var m = String(state).match(/\[([^\[\]]*=[^\[\]]*)\]$/)
  return m ? `${id}[${m[1]}]` : id
}

function mdlItem(stack) {
  if (!stack || stack.isEmpty()) return 'nothing'
  return `${stack.getCount()}x ${$MdlRegistries.ITEM.getKey(stack.getItem())}`
}

// Item id -> total count over every slot of a Container (player inventory incl. armour + offhand, a chest...)
function mdlCounts(container) {
  var counts = {}
  var n = container.getContainerSize()
  for (var i = 0; i < n; i++) {
    var st = container.getItem(i)
    if (st && !st.isEmpty()) {
      var id = String($MdlRegistries.ITEM.getKey(st.getItem()))
      counts[id] = (counts[id] || 0) + st.getCount()
    }
  }
  return counts
}

function mdlCountsLine(counts, max) {
  var ids = Object.keys(counts).sort((a, b) => counts[b] - counts[a])
  var parts = ids.slice(0, max).map(k => `${counts[k]}x ${k}`)
  return (parts.join(', ') || 'empty') + (ids.length > max ? `, +${ids.length - max} more kinds` : '')
}

function mdlInvLine(counts) {
  return 'inv: ' + Object.keys(counts).map(k => `${k}=${counts[k]}`).join(' ')
}

function mdlIter(coll, fn) {
  var it = coll.iterator()
  while (it.hasNext()) fn(it.next())
}

function mdlNodeOf(be) {
  // AE2 block entities and cable buses are IInWorldGridNodeHost: try the cable's own node, then each side.
  if (!be || !be.getGridNode) return null
  var node = null
  try { node = be.getGridNode(null) } catch (e) {}
  if (node) return node
  for (const d of $MdlDirection.values()) {
    try { node = be.getGridNode(d) } catch (e) {}
    if (node) return node
  }
  if (be.getMainNode) { try { return be.getMainNode().getNode() } catch (e) {} }
  return null
}

function mdlNodeName(n) {
  try {
    var v = n.getVisualRepresentation()
    if (v) return String(v.getId ? v.getId() : v).replace(/^.*?\{|\}.*$/g, '')
  } catch (e) {}
  try { return String(n.getOwner().getClass().getSimpleName()) } catch (e) {}
  return 'unknown'
}

function mdlAe2(lines, be) {
  var node = mdlNodeOf(be)
  if (!node) return
  try {
    lines.push(`ae2 node: active=${node.isActive()} powered=${node.isPowered()} online=${node.isOnline ? node.isOnline() : '?'} ` +
      `channels_used=${node.getUsedChannels()}`)
  } catch (e) { lines.push('ae2 node: ' + e) }
  var grid
  try { grid = node.getGrid() } catch (e) {}
  if (!grid) { lines.push('ae2 network: none (not connected to anything)'); return }
  try {
    var p = grid.getPathingService()
    lines.push(`ae2 network: ${grid.size()} devices, controller=${p.getControllerState()}, booting=${p.isNetworkBooting()}, ` +
      `channel_mode=${p.getChannelMode ? p.getChannelMode() : '?'}, channels_used=${p.getUsedChannels ? p.getUsedChannels() : '?'}`)
  } catch (e) { lines.push('ae2 pathing: ' + e) }
  try {
    var en = grid.getEnergyService()
    lines.push(`ae2 power: powered=${en.isNetworkPowered()}, stored=${Math.round(en.getStoredPower())}/${Math.round(en.getMaxStoredPower())} AE, ` +
      `use=${en.getAvgPowerUsage().toFixed(1)} AE/t, input=${en.getAvgPowerInjection().toFixed(1)} AE/t`)
  } catch (e) { lines.push('ae2 power: ' + e) }
  try {
    var cs = grid.getCraftingService()
    var cpus = []
    mdlIter(cs.getCpus(), c => {
      var s = `${c.isBusy() ? 'BUSY' : 'idle'} ${Math.round(c.getAvailableStorage() / 1024)}k/${c.getCoProcessors()}cop`
      try { var j = c.getJobStatus(); if (j) s += ` making ${j.crafting()}` } catch (e) {}
      cpus.push(s)
    })
    var craftable = '?'
    try { craftable = cs.getCraftables(k => true).size() } catch (e) {}
    lines.push(`ae2 crafting: ${cpus.length} CPUs [${cpus.join('; ') || 'none - autocrafting needs a crafting CPU'}], ${craftable} craftable items from patterns`)
  } catch (e) { lines.push('ae2 crafting: ' + e) }
  try {
    var kinds = {}
    mdlIter(grid.getNodes(), n => {
      var k = mdlNodeName(n)
      var r = kinds[k] || (kinds[k] = { all: 0, off: 0 })
      r.all++
      try { if (!n.isActive()) r.off++ } catch (e) {}
    })
    var parts = Object.keys(kinds).sort((a, b) => kinds[b].all - kinds[a].all).slice(0, 25)
      .map(k => `${k} x${kinds[k].all}${kinds[k].off ? ` (${kinds[k].off} OFFLINE)` : ''}`)
    lines.push('ae2 devices: ' + parts.join(', '))
  } catch (e) { lines.push('ae2 devices: ' + e) }
}


function mdlDescribe(lines, level, pos, face) {
  var state = level.getBlockState(pos)
  lines.push(`looking at: ${mdlBlock(state)} at ${pos.getX()} ${pos.getY()} ${pos.getZ()}${face ? ', face ' + face : ''}`)
  var nb = []
  for (const d of $MdlDirection.values()) nb.push(`${d}=${mdlBlock(level.getBlockState(pos.relative(d))).replace(/\[.*$/, '')}`)
  lines.push('neighbours: ' + nb.join(', '))
  var be = level.getBlockEntity(pos)
  if (be) {
    try {
      var nbt = String(be.saveWithoutMetadata(level.registryAccess()))
      if (nbt.length > 1400) nbt = nbt.substring(0, 1400) + '...(cut)'
      lines.push('block data: ' + nbt)
    } catch (e) { lines.push('block data: ' + e) }
    mdlAe2(lines, be)
  }
}

// Console and RCON only (no player can run it): 26.1 has no hasPermission on the command source.
function mdlConsoleOnly(s) {
  try { return s.getPlayer() == null } catch (e) { return false }
}

function mdlSend(src, lines) {
  var out = lines.join('\n')
  if (out.length > 3600) out = out.substring(0, 3600) + '...(cut)'
  src.sendSystemMessage($MdlComponent.literal(out))
}

ServerEvents.commandRegistry(event => {
  const { commands: Commands, arguments: Arguments } = event
  event.register(Commands.literal('mdlook').requires(mdlConsoleOnly)
    .then(Commands.argument('player', Arguments.STRING.create(event)).executes(ctx => {
      var name = Arguments.STRING.getResult(ctx, 'player')
      var src = ctx.source
      var player = src.getServer().getPlayerList().getPlayerByName(name)
      var lines = []
      if (!player) {
        lines.push(`player ${name} is not online on this server`)
      } else {
        var level = player.level()
        try {
          lines.push(`player: at ${Math.floor(player.getX())} ${Math.floor(player.getY())} ${Math.floor(player.getZ())} in ` +
            `${level.dimension().location ? level.dimension().location() : level.dimension()}, facing ${player.getDirection()}, ` +
            `holding ${mdlItem(player.getMainHandItem())}`)
        } catch (e) { lines.push('player: ' + e) }
        try { lines.push('inventory: ' + mdlCountsLine(mdlCounts(player.getInventory()), 40)) } catch (e) { lines.push('inventory: ' + e) }
        try {
          var menu = player.containerMenu
          if (menu && menu !== player.inventoryMenu) {
            var type = '?'
            try { type = $MdlRegistries.MENU.getKey(menu.getType()) } catch (e) {}
            lines.push(`open screen: ${type}`)
          }
        } catch (e) {}
        try {
          var hit = player.pick(12.0, 1.0, false)
          if (String(hit.getType()) !== 'BLOCK') {
            lines.push('looking at: no block within 12 blocks')
          } else {
            mdlDescribe(lines, level, hit.getBlockPos(), hit.getDirection())
          }
        } catch (e) { lines.push('looking at: ' + e) }
      }
      mdlSend(src, lines)
      return 1
    })))
  // /mdinv <player>: the inventory only, every item id with its count (checklist auto-ticks)
  event.register(Commands.literal('mdinv').requires(mdlConsoleOnly)
    .then(Commands.argument('player', Arguments.STRING.create(event)).executes(ctx => {
      var name = Arguments.STRING.getResult(ctx, 'player')
      var player = ctx.source.getServer().getPlayerList().getPlayerByName(name)
      var out
      if (!player) out = `player ${name} is not online on this server`
      else { try { out = mdlInvLine(mdlCounts(player.getInventory())) } catch (e) { out = 'inv error: ' + e } }
      ctx.source.sendSystemMessage($MdlComponent.literal(out))
      return 1
    })))
  // /mdinvat <x> <y> <z>: the same count line for a container block (testing without a player)
  event.register(Commands.literal('mdinvat').requires(mdlConsoleOnly)
    .then(Commands.argument('x', Arguments.INTEGER.create(event))
    .then(Commands.argument('y', Arguments.INTEGER.create(event))
    .then(Commands.argument('z', Arguments.INTEGER.create(event)).executes(ctx => {
      var g = k => Arguments.INTEGER.getResult(ctx, k)
      var out
      try {
        var be = ctx.source.level.getBlockEntity(new $MdlBlockPos(g('x'), g('y'), g('z')))
        out = be ? mdlInvLine(mdlCounts(be)) + ' | ' + mdlCountsLine(mdlCounts(be), 40) : 'no block entity there'
      } catch (e) { out = 'inv error: ' + e }
      ctx.source.sendSystemMessage($MdlComponent.literal(out))
      return 1
    })))))
  // /mdlookat <x> <y> <z>: the same block + AE2 report without a player (for testing on a server nobody is on)
  event.register(Commands.literal('mdlookat').requires(mdlConsoleOnly)
    .then(Commands.argument('x', Arguments.INTEGER.create(event))
    .then(Commands.argument('y', Arguments.INTEGER.create(event))
    .then(Commands.argument('z', Arguments.INTEGER.create(event)).executes(ctx => {
      var g = k => Arguments.INTEGER.getResult(ctx, k)
      var lines = []
      try { mdlDescribe(lines, ctx.source.level, new $MdlBlockPos(g('x'), g('y'), g('z')), null) } catch (e) { lines.push('error: ' + e) }
      mdlSend(ctx.source, lines)
      return 1
    })))))
})
