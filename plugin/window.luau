local tern = require("tern")

-- A scheduled check runs in a fresh VM. Only report the matching agent's
-- final assistant text, never the prompt, command output or other panes.
local check = [[return function(ev, cx, state)
    if ev.ev ~= "agent_finished" or ev.pane ~= %s then return nil end
    local prefix = "Agent #" .. ev.pane
    if ev.result == "closed" or ev.result == "exited" then
        return prefix .. " " .. ev.result .. " before a result was confirmed."
    end
    local report = ev.result == "done" and " finished its turn." or " reported a failure."
    local ok, messages = pcall(function() return cx.agents:transcript(ev.pane, {last = 1}) end)
    local last = ok and messages and messages[#messages]
    if last and last.role == "assistant" and type(last.text) == "string" and last.text:find("%%S") then
        return prefix .. report .. "\n\n" .. last.text
    end
    return prefix .. report .. " No final message was available. Check the agent pane for details."
end]]

local function watch(pane, cx, launching)
    if type(pane) ~= "number" or pane < 1 or pane >= 2^53 or pane % 1 ~= 0 then
        error("Expected the numeric pane returned by the agent launch")
    end
    local title = "Carly Pet · Agent #" .. pane
    for _, task in ipairs(tern.carly.tasks()) do
        if task.title == title and task.pane == pane and not task.paused and task.on == "agent_finished" then
            return {pane = pane, watch = task.id}
        end
    end
    if not launching then
        local found = nil
        for _, row in ipairs(cx.agents:list()) do
            if row.pane == pane then found = row break end
        end
        if not found or found.state == "exited" then error("No live agent at that pane") end
        if found.state == "idle" then
            return {pane = pane, state = "idle", instruction = "Check cx.agents:wait for an already available result before reporting."}
        end
    end
    local id = tern.carly.schedule({title = title, pane = pane, on = "agent_finished", once = true,
                                    check = string.format(check, string.format("%.0f", pane))})
    return {pane = pane, watch = id}
end

tern.carly.export("watch", {
    sig = "(pane: number) -> {pane: number, watch: number?}",
    doc = "Watch only an agent you delegated, by exact pane. A one-shot completion alert returns its report without another model call. An idle result needs a direct check.",
}, function(pane, cx, call)
    return watch(pane, cx, false)
end)

tern.carly.export("start", {
    sig = "(spec: {prompt: string, cwd: string, command: string?, how: string?}) -> {pane: number, watch: number?}",
    doc = "Use instead of cx.agents:start for requested delegations. Starts on the current host and registers completion in the same call. Verify the host first. If a pane is returned never relaunch it just because monitoring failed.",
}, function(spec, cx, call)
    local pane = cx.agents:start(spec)
    local ok, result = pcall(watch, pane, cx, true)
    if ok then return result end
    return {pane = pane, warning = "Started but watch failed; await this pane directly. Do not relaunch.", reason = tostring(result)}
end)

tern.carly.context(function(cx)
    return [[For authorized delegation verify the host, then use await(plugins["carly-pet"].start(spec)) or await(plugins["carly-pet"].watch(pane)) on your own existing agent. Use await(cx.agents:wait(pane,{timeout=30000})) when practical. A watch ID means monitoring, not success. Never claim background work without a live job.]]
end)
