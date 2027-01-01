local mac = tern.runtime.os == "macos"
local paste = if mac then "⌘V" else "Ctrl+Shift+V"
local heart = if mac then "⌃⌥H" else "Ctrl+Alt+H"
tern.css("shortcut", [[
    .tn-cy-block .cb-tag::after { content: "Paste image  ]] .. paste .. [[   ·   Heart reply  ]] .. heart .. [["; }
]])

local function inCarly(cx)
    local id = cx.session:focused()
    local pane = id and cx.session:pane(id)
    return pane ~= nil and pane.kind == "carly"
end

-- Tern reads the clipboard itself and inserts attachment tokens at the caret.
-- Never copy the image into Lua, open the floating pill or submit the draft.
tern.command({
    id = "paste_image",
    title = "Paste image into Carly",
    description = "Paste from the clipboard into the current Carly draft",
    icon = "image",
    available = inCarly,
    run = function(cx)
        if inCarly(cx) then cx:action("edit.paste") end
    end,
})

-- Carly blocks in a window share a transcript. Keep only local fingerprints,
-- not a second copy of the chat. A turn can have no answer or be an alert.
local marks = {}
local watch = nil
local function tailState(cx, pane)
    local tail = cx.session:read(pane, {rows = 1})
    if not tail or tail.kind ~= "carly" then return 0, nil end
    local first = tail.messages[1]
    if not first then return tail.more, nil end
    -- Streaming text doesn't affect earlier hearts. Only compare an answer
    -- when it has a badge of its own.
    local pair = marks[tail.more + 1]
    local answer = pair and pair.answer and tail.messages[2]
    return tail.more + 1, tern.sha256(first.from .. "\0" .. first.text .. "\0" .. (answer and answer.text or ""))
end

local function transcript(cx, pane, target)
    local count, tail = tailState(cx, pane)
    if count == 0 then return nil end
    local depth = if target then math.max(1, count - target + 1) else 50
    for index in pairs(marks) do
        depth = math.max(depth, count - index + 1)
    end
    local block = cx.session:read(pane, {rows = math.min(depth, 500)})
    if not block or block.kind ~= "carly" then return nil end
    local rows = {}
    local index = block.more
    for _, message in ipairs(block.messages) do
        if message.from == "you" then
            index += 1
            rows[index] = {question = message.text}
        elseif message.from == "carly" then
            if not rows[index] or rows[index].answer then
                index += 1
                rows[index] = {}
            end
            rows[index].answer = message.text
        end
    end
    -- The reader flattens turns. Don't guess when e.g. an unanswered question
    -- immediately followed by an alert makes the grouping ambiguous.
    if index ~= count then return nil end
    return {rows = rows, first = block.more + 1, last = index, tail = tail}
end

local function key(row, side)
    if not row or not row[side] then return nil end
    if side == "question" then return tern.sha256(row.question) end
    return tern.sha256((row.question or "") .. "\0" .. row.answer)
end

local function paint(pane, chat)
    if watch then watch:cancel() watch = nil end
    local selectors = {}
    for index, pair in pairs(marks) do
        local row = chat and chat.rows[index]
        for side, fingerprint in pairs(pair) do
            if key(row, side) ~= fingerprint then
                pair[side] = nil
            else
                local target = if side == "question" then ".cb-side.out .cb-bubble" else ".cb-side.in .cb-reply"
                table.insert(selectors, string.format(
                    ".tn-cy-block .cb-list:has(> .cb-turn:nth-child(%d):last-child) > .cb-turn:nth-child(%d) %s",
                    chat.last, index, target))
            end
        end
        if not next(pair) then marks[index] = nil end
    end
    -- Only numeric positions and fixed selectors enter the stylesheet.
    tern.css("hearts", if #selectors == 0 then "" else table.concat(selectors, ",") .. " { --pet-heart: flex; }")
    if #selectors == 0 then return end

    -- There is no transcript-change event. Check just the newest turn while
    -- hearts are visible, and remap only when the list changes.
    local count, last = chat.last, chat.tail
    local function refresh(fresh)
        local p = fresh.session:pane(pane)
        if not p or p.kind ~= "carly" then
            for _, other in ipairs(fresh.session:panes()) do
                if other.kind == "carly" then
                    paint(other.pane, transcript(fresh, other.pane))
                    return
                end
            end
            paint(nil, nil)
            return
        end
        local size, tail = tailState(fresh, pane)
        if size ~= count or tail ~= last then
            paint(pane, transcript(fresh, pane))
        else
            watch = tern.timer(1000, refresh)
        end
    end
    watch = tern.timer(1000, refresh)
end

local function mark(pane, chat, index, side, value)
    marks[index] = marks[index] or {}
    marks[index][side] = value
    paint(pane, chat)
end

-- Native Carly doesn't publish mouse events. Ask Tern for just the geometry of
-- the hovered reply, never text or the whole window. Don't guess from selected
-- words: the same answer may occur more than once.
local bubble = ".tn-pane.carly.on .cb-list > .cb-turn > .cb-side.in > .cb-reply:hover"
local interactive = ":is(a,button,.code,pre)"
local geometry = bubble .. ", " .. bubble .. " " .. interactive
local hovered = bubble .. ":not(:has(" .. interactive .. ":hover))"
local home = tern.getenv("HOME") or ""
local cli = "tern"
local socket = tern.getenv("TERN_DAEMON_SOCKET")
if mac then
    local app = "/Applications/Tern.app/Contents/MacOS/tern"
    cli = if tern.fs.exists(home .. app) then home .. app else app
    socket = socket or home .. "/Library/Application Support/Tern/daemon.sock"
else
    local runtime = tern.getenv("XDG_RUNTIME_DIR")
    if runtime then socket = socket or runtime .. "/tern/daemon.sock" end
end

local focusVersion = 0
local function heartAt(cx, x, y)
    if not inCarly(cx) or not socket or not tern.fs.exists(socket) then return end
    local pane = cx.session:focused()
    local start, version = tern.now(), focusVersion
    local opts = {timeout_ms = 500, env = {TERN_PANE_SOCKET = socket, TERN_WINDOW_SOCKET = ""}}
    tern.process.run({cli, "ctl", "dump", if x then geometry else hovered}, opts, function(result, fresh)
        if result.status ~= 0 or tern.now() - start > 500 then return end
        if version ~= focusVersion or fresh.session:focused() ~= pane then return end
        local ok, dump = pcall(tern.json.decode, result.stdout)
        if not ok or not dump.elements then return end
        local hit = dump.elements[1]
        if not hit or not hit.visible then return end
        if x then
            -- X11 reports pixels; Quartz already reports points.
            if not mac then
                local scale = dump.header.viewport.deviceScaleFactor
                x, y = x / scale, y / scale
            end
            -- Document order: inside the bubble, outside every interactive
            -- descendant, even if the pointer has moved off a link since.
            for i, element in ipairs(dump.elements) do
                local left, top, width, height = table.unpack(element.rect)
                local inside = x >= left and x < left + width and y >= top and y < top + height
                if inside ~= (i == 1) then return end
            end
        end
        -- The matched bubble is exactly two divs below its turn.
        local index = tonumber(hit.nth:match(">div:nth%-of%-type%((%d+)%)>div:nth%-of%-type%(%d+%)>div:nth%-of%-type%(%d+%)$"))
        if not index then return end
        local chat = transcript(fresh, pane, index)
        local row = chat and chat.rows[index]
        if not row or not row.answer or not row.answer:find("%S") then return end
        local id = key(row, "answer")
        local liked = marks[index] and marks[index].answer == id
        mark(pane, chat, index, "answer", if liked then nil else id)
    end)
end

-- A compositor can invoke this action directly on native Wayland.
tern.command({
    id = "heart_hovered",
    title = "Heart the reply under the pointer",
    available = inCarly,
    run = function(cx) heartAt(cx) end,
})

local listener, listeningPane
local compiling = false
local function stopListening()
    if listener then listener:kill() end
    listener, listeningPane = nil, nil
end

local function listen(cx)
    local pane = if inCarly(cx) then cx.session:focused() else nil
    if pane == listeningPane then return end
    stopListening()
    if not pane or compiling then return end

    local args
    if mac then
        -- Build once per source revision. A compiler is not a pane listener:
        -- switching tabs should neither orphan it nor launch a second copy.
        local source = tern.plugin.dir .. "/right-click.swift"
        local binary = tern.plugin.data .. "/right-click-" .. tern.sha256(tern.fs.read(source))
        if not tern.fs.exists(binary) then
            compiling = true
            tern.process.run({"/bin/sh", "-ec", [[
                /usr/bin/xcode-select --print-path >/dev/null
                tmp=$(/usr/bin/mktemp "$2.XXXXXXXX")
                trap '/bin/rm -f "$tmp"' EXIT
                /usr/bin/swiftc "$1" -o "$tmp"
                /bin/mv -f "$tmp" "$2"
            ]], "right-click", source, binary}, {timeout_ms = 60000}, function(result, fresh)
                compiling = false
                if result.status == 0 then listen(fresh) end
            end)
            return
        end
        args = {binary}
    elseif tern.runtime.os == "linux" and (tern.getenv("DISPLAY") or "") ~= ""
        and (tern.getenv("WAYLAND_DISPLAY") or "") == "" then
        args = {"/usr/bin/python3", "-I", tern.plugin.dir .. "/right-click.py"}
    else
        return
    end
    local child
    child = tern.process.spawn(args, {
        stdout = function(line, fresh)
            if child ~= listener or fresh.session:focused() ~= pane then return end
            local x, y = line:match("^(%d+) (%d+)$")
            if x then heartAt(fresh, tonumber(x), tonumber(y)) end
        end,
        exit = function()
            if child == listener then listener, listeningPane = nil, nil end
        end,
    })
    listener, listeningPane = child, pane
end

tern.on("focus", function(_, cx)
    focusVersion += 1
    listen(cx)
end)
tern.on("pane_closed", function(ev)
    if ev.pane == listeningPane then stopListening() end
end)
tern.on("unload", stopListening)
-- window_start alone doesn't run again on a plugin reload.
tern.timer(0, listen)

local function excerpt(text)
    local line = text:gsub("%s+", " ")
    local cut = utf8.offset(line, 81)
    return if cut then line:sub(1, cut - 1) .. "…" else line
end

tern.command({
    id = "heart_reply",
    title = "Heart a reply",
    icon = "sparkle",
    description = "Choose a recent Carly reply to add or remove a heart",
    keys = {"ctrl+alt+h"},
    available = inCarly,
    run = function(cx)
        if not inCarly(cx) then return end
        local pane = cx.session:focused()
        local chat = transcript(cx, pane)
        local items = {}
        if chat then
            for index = chat.last, math.max(chat.first, chat.last - 49), -1 do
                local row = chat.rows[index]
                if row.answer and row.answer:find("%S") then
                    local id = key(row, "answer")
                    local liked = marks[index] and marks[index].answer == id
                    table.insert(items, {
                        label = excerpt(row.answer), detail = if liked then "Remove heart" else excerpt(row.question or ""),
                        current = liked, index = index, fingerprint = id,
                    })
                end
            end
        end
        if #items == 0 then cx:toast("info", "No recent replies to heart") return end
        cx:pick({items = items, placeholder = "Heart a reply", icon = "sparkle", action = "toggle heart"}):next(function(item, _, fresh)
            if not item then return end
            local current = transcript(fresh, pane)
            if not current or key(current.rows[item.index], "answer") ~= item.fingerprint then
                fresh:toast("info", "That reply changed. Choose it again.")
                return
            end
            mark(pane, current, item.index, "answer", if item.current then nil else item.fingerprint)
        end)
    end,
})

tern.carly.export("heart", {
    sig = "(opening: string) -> boolean",
    doc = "Put a heart on the current user's message in the focused Carly block. Use a unique literal opening phrase, not a reply or a tool result.",
}, function(opening, cx, call)
    if not inCarly(cx) or type(opening) ~= "string" or not opening:find("%S") then return false end
    local pane = cx.session:focused()
    local chat = transcript(cx, pane)
    if not chat then return false end
    -- Never search backwards: a queued follow-up may have overtaken this call.
    local row = chat.rows[chat.last]
    if not row.question or row.answer or row.question:sub(1, #opening) ~= opening then return false end
    for index = chat.last - 1, chat.first, -1 do
        local earlier = chat.rows[index]
        if earlier.answer then break end
        if earlier.question and earlier.question:sub(1, #opening) == opening then return false end
    end
    mark(pane, chat, chat.last, "question", key(row, "question"))
    return true
end)

tern.carly.context(function(cx)
    if not inCarly(cx) then return nil end
    return [[For heartfelt thanks, affection or a shared win, you may quietly heart the current user message with await(plugins["carly-block"].heart("unique opening words of their message")). Use sparingly. Skip routine requests, bad news and quoted text. Don't mention the tool.]]
end)
