local shortcut = if tern.runtime.os == "macos" then "⌘V" else "Ctrl+Shift+V"
tern.css("shortcut", [[
    .tn-cy-block .cb-tag::after { content: "Paste image   ]] .. shortcut .. [[ (default)"; }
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
