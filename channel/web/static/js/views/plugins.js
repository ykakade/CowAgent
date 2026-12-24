/* Plugins tab of the capabilities view: the list, and one plugin's detail.
   Classic script sharing one global scope with the others; postJson() and the
   tab switching live in skills.js. */

// =====================================================================
// Plugins
// =====================================================================

// Spelled out rather than built from the id, so an event or a permission this
// console does not know yet falls back to its own name.
const PLUGIN_PERMISSION_KEYS = {
    'network': 'plugin_perm_network',
    'fs.read': 'plugin_perm_fs_read',
    'fs.write': 'plugin_perm_fs_write',
    'shell': 'plugin_perm_shell',
    'send': 'plugin_perm_send',
    'hook.modify': 'plugin_perm_hook_modify',
    'identity': 'plugin_perm_identity',
};
const PLUGIN_EVENT_KEYS = {
    'message.in': 'plugin_event_message_in',
    'prompt.build': 'plugin_event_prompt_build',
    'tool.before': 'plugin_event_tool_before',
    'tool.after': 'plugin_event_tool_after',
    'reply.render': 'plugin_event_reply_render',
    'turn.end': 'plugin_event_turn_end',
    'identity.resolve': 'plugin_event_identity_resolve',
};
const PLUGIN_KIND_KEYS = {
    tools: 'plugin_kind_tools',
    commands: 'plugin_kind_commands',
    skills: 'plugin_kind_skills',
    mcp: 'plugin_kind_mcp',
    channels: 'plugin_kind_channels',
    providers: 'plugin_kind_providers',
    agents: 'plugin_kind_agents',
    devices: 'plugin_kind_devices',
};

let pluginDetail = null;
let pluginBusy = false;
let pluginDetailBound = false;
let pluginDetailFocus = null;

function pluginUrl(id, action) {
    return `/api/plugins/${encodeURIComponent(id)}${action ? `/${action}` : ''}`;
}

function pluginPermissionText(permission) {
    return t(PLUGIN_PERMISSION_KEYS[permission] || 'plugin_perm_unknown');
}

function pluginStatus(plugin) {
    if (plugin.enabled) {
        return { key: 'plugin_on', cls: 'bg-emerald-50 text-emerald-600 dark:bg-emerald-900/20 dark:text-emerald-400' };
    }
    if (plugin.error) {
        return { key: 'plugin_failed', cls: 'bg-red-50 text-red-600 dark:bg-red-900/20 dark:text-red-400' };
    }
    return { key: 'plugin_off', cls: 'bg-slate-100 text-slate-500 dark:bg-white/10 dark:text-slate-400' };
}

async function loadPluginsSection() {
    const listEl = document.getElementById('plugins-list');
    if (!listEl) return;
    const emptyEl = document.getElementById('plugins-empty');
    const errorEl = document.getElementById('plugins-error');
    const badge = document.getElementById('plugins-count-badge');
    try {
        const res = await fetch('/api/plugins');
        const data = await res.json();
        if (data.status !== 'success') throw new Error(data.message || '');
        const plugins = data.plugins || [];
        errorEl.classList.add('hidden');
        badge.textContent = plugins.length;
        badge.classList.toggle('hidden', !plugins.length);
        emptyEl.classList.toggle('hidden', plugins.length > 0);
        listEl.classList.toggle('hidden', !plugins.length);
        listEl.innerHTML = '';
        plugins.forEach(plugin => listEl.appendChild(renderPluginCard(plugin)));
    } catch (err) {
        errorEl.textContent = [t('plugins_load_failed'), err.message].filter(Boolean).join(': ');
        errorEl.classList.remove('hidden');
        emptyEl.classList.add('hidden');
        listEl.classList.add('hidden');
    }
}

function pluginSwitch(plugin) {
    const on = plugin.enabled;
    const label = t(on ? 'plugin_disable' : 'plugin_enable');
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('role', 'switch');
    button.setAttribute('aria-checked', String(on));
    button.setAttribute('aria-label', label);
    button.title = label;
    button.className = 'relative inline-flex h-4 w-7 flex-shrink-0 cursor-pointer rounded-full transition-colors duration-200 '
        + (on ? 'bg-primary-400' : 'bg-slate-200 dark:bg-slate-700');
    button.innerHTML = `<span class="inline-block h-3 w-3 mt-0.5 rounded-full bg-white shadow transform transition-transform duration-200 ${on ? 'translate-x-3' : 'translate-x-0.5'}"></span>`;
    button.onclick = (e) => {
        e.stopPropagation();
        if (on) runPluginAction(plugin, 'disable');
        else confirmPluginPermissions(plugin, 'enable');
    };
    return button;
}

function renderPluginCard(plugin) {
    const status = pluginStatus(plugin);
    const card = document.createElement('div');
    card.className = 'bg-panel rounded-xl border border-slate-200 dark:border-white/10 p-4 flex items-start gap-3 '
        + 'cursor-pointer hover:border-slate-300 dark:hover:border-white/20 transition-colors';
    const chips = [
        ...plugin.permissions.map(p => ({ text: p, title: pluginPermissionText(p) })),
        ...[...new Set(plugin.hooks.map(h => h.event))].map(event => ({
            text: event, title: PLUGIN_EVENT_KEYS[event] ? t(PLUGIN_EVENT_KEYS[event]) : event, hook: true,
        })),
    ];
    card.innerHTML = `
        <div class="w-9 h-9 rounded-lg bg-primary-50 dark:bg-primary-900/20 flex items-center justify-center flex-shrink-0">
            <i class="fas fa-puzzle-piece ${plugin.enabled ? 'text-primary-500' : 'text-slate-300 dark:text-slate-600'} text-sm"></i>
        </div>
        <div class="flex-1 min-w-0">
            <div class="flex items-center gap-2 mb-1" data-plugin-head>
                <button type="button" data-plugin-open class="min-w-0 text-left font-medium text-sm text-slate-700 dark:text-slate-200 truncate cursor-pointer">${escapeHtml(plugin.name)}</button>
                <span class="flex-shrink-0 text-[10px] text-slate-400 dark:text-slate-500 font-mono">${escapeHtml(plugin.version)}</span>
                <span class="flex-shrink-0 px-1.5 py-0.5 rounded-full text-[10px] ${status.cls}">${escapeHtml(t(status.key))}</span>
                <span class="flex-1"></span>
            </div>
            <p class="text-xs text-slate-400 dark:text-slate-500 line-clamp-2">${escapeHtml(plugin.description || '--')}</p>
            ${plugin.error ? `<p class="text-xs text-red-500 mt-1 line-clamp-2 break-words">${escapeHtml(plugin.error)}</p>` : ''}
            ${chips.length ? `<div class="flex flex-wrap gap-1 mt-2">${chips.map(c => `
                <span class="px-1.5 py-0.5 rounded text-[10px] font-mono ${c.hook
                    ? 'bg-blue-50 text-blue-600 dark:bg-blue-900/20 dark:text-blue-400'
                    : 'bg-amber-50 text-amber-600 dark:bg-amber-900/20 dark:text-amber-400'}" title="${escapeHtml(c.title)}">${escapeHtml(c.text)}</span>`).join('')}</div>` : ''}
        </div>`;
    card.querySelector('[data-plugin-head]').appendChild(pluginSwitch(plugin));
    card.onclick = () => openPluginDetail(plugin.id);
    return card;
}

// ---------------------------------------------------------------------
// Actions
// ---------------------------------------------------------------------

/** Show what the plugin asks for; `run` gets exactly the permissions shown. */
function askPluginPermissions(plugin, titleKey, okKey, run) {
    const permissions = [...plugin.permissions];
    showConfirmDialog({
        title: t(titleKey).replace('{name}', () => plugin.name),
        message: '',
        okText: t(okKey),
        tone: 'primary',
        onConfirm: () => run(permissions),
    });
    // showConfirmDialog() sets plain text, and a list is easier to judge.
    document.getElementById('confirm-dialog-message').innerHTML = (permissions.length ? `
        <span class="block">${escapeHtml(t('plugin_asks_for'))}</span>
        <span class="block my-2 space-y-1.5">${permissions.map(p => `
            <span class="block"><code class="text-xs text-amber-600 dark:text-amber-400">${escapeHtml(p)}</code>
            <span class="block text-xs">${escapeHtml(pluginPermissionText(p))}</span></span>`).join('')}</span>`
        : `<span class="block mb-2">${escapeHtml(t('plugin_no_permissions'))}</span>`)
        + `<span class="block text-xs">${escapeHtml(t('plugin_enable_warn'))}</span>`;
}

function confirmPluginPermissions(plugin, action) {
    askPluginPermissions(plugin, action === 'enable' ? 'plugin_enable_title' : 'plugin_reload_title',
        action === 'enable' ? 'plugin_enable' : 'plugin_reload',
        permissions => runPluginAction(plugin, action, permissions));
}

/**
 * Send one change and show the plugin as the server left it. `retry` runs when
 * the manifest asks for more than the owner approved, with the current plugin.
 */
async function sendPluginChange(url, body, method, retry) {
    if (pluginBusy) return false;
    pluginBusy = true;
    updatePluginButtons();
    let data;
    try {
        data = await postJson(url, body, method);
    } catch (err) {
        data = { status: 'error', message: err.message };
    } finally {
        pluginBusy = false;
        updatePluginButtons();
    }
    if (data.status !== 'success' && data.code === 'permissions_not_approved' && data.plugin) {
        retry(data.plugin);
        return false;
    }
    if (data.plugin && pluginDetail && pluginDetail.id === data.plugin.id) {
        pluginDetail = data.plugin;
        renderPluginDetail();
    }
    if (data.status !== 'success') _wsToast(data.message || t('plugin_action_failed'));
    loadPluginsSection();
    return data.status === 'success';
}

function runPluginAction(plugin, action, permissions = []) {
    return sendPluginChange(pluginUrl(plugin.id, action), { permissions }, 'POST',
        current => confirmPluginPermissions(current, action));
}

function removePlugin(plugin) {
    showConfirmDialog({
        title: `${t('plugin_remove')} ${plugin.name}`,
        message: t('plugin_remove_confirm'),
        okText: t('plugin_remove'),
        onConfirm: async () => {
            if (await sendPluginChange(pluginUrl(plugin.id), {}, 'DELETE', () => {})) closePluginDetail();
        },
    });
}

// ---------------------------------------------------------------------
// Detail
// ---------------------------------------------------------------------

function bindPluginDetail() {
    if (pluginDetailBound) return;
    pluginDetailBound = true;
    const overlay = document.getElementById('plugin-detail-overlay');
    overlay.addEventListener('click', (e) => { if (e.target === overlay) closePluginDetail(); });
    document.getElementById('plugin-detail-close').onclick = closePluginDetail;
    document.getElementById('plugin-detail-remove').onclick = () => removePlugin(pluginDetail);
    document.getElementById('plugin-detail-reload').onclick = () => runPluginAction(pluginDetail, 'reload');
    document.getElementById('plugin-detail-save').onclick = () => savePluginConfig();
    document.addEventListener('keydown', (e) => {
        if (e.key !== 'Escape' || !pluginDetail) return;
        // The confirm dialog opens on top of this one.
        if (document.getElementById('confirm-dialog-overlay').classList.contains('hidden')) closePluginDetail();
    });
}

async function openPluginDetail(id) {
    bindPluginDetail();
    const focus = document.activeElement;
    let data;
    try {
        data = await (await fetch(pluginUrl(id))).json();
    } catch (err) {
        data = { message: err.message };
    }
    if (data.status !== 'success') {
        _wsToast(data.message || t('plugins_load_failed'));
        return;
    }
    pluginDetail = data.plugin;
    pluginDetailFocus = focus;
    renderPluginDetail();
    document.getElementById('plugin-detail-overlay').classList.remove('hidden');
    document.getElementById('plugin-detail-close').focus();
}

function closePluginDetail() {
    pluginDetail = null;
    document.getElementById('plugin-detail-overlay').classList.add('hidden');
    pluginDetailFocus?.focus?.();
    pluginDetailFocus = null;
}

function updatePluginButtons() {
    ['remove', 'reload', 'save'].forEach(name => setButtonBusy(document.getElementById(`plugin-detail-${name}`), pluginBusy));
}

function pluginSection(titleKey, html) {
    return `<section><h4 class="cap-section-title mb-2">${escapeHtml(t(titleKey))}</h4>${html}</section>`;
}

function pluginNote(key) {
    return `<p class="text-xs text-slate-400 dark:text-slate-500">${escapeHtml(t(key))}</p>`;
}

function pluginPermissionsHtml(plugin) {
    if (!plugin.permissions.length) return pluginNote('plugin_no_permissions');
    return `<ul class="space-y-1.5">${plugin.permissions.map(p => `
        <li class="flex items-baseline gap-2 text-xs text-slate-500 dark:text-slate-400">
            <code class="flex-shrink-0 text-amber-600 dark:text-amber-400">${escapeHtml(p)}</code>
            <span>${escapeHtml(pluginPermissionText(p))}</span>
        </li>`).join('')}</ul>`;
}

function pluginHooksHtml(plugin) {
    // Hooks are registered by the plugin's own code, so one that is off has none to show.
    if (!plugin.enabled) return pluginNote('plugin_hooks_off');
    if (!plugin.hooks.length) return pluginNote('plugin_hooks_none');
    return `<ul class="space-y-2">${plugin.hooks.map(h => `
        <li class="text-xs">
            <div class="flex flex-wrap items-center gap-2">
                <code class="text-slate-700 dark:text-slate-200">${escapeHtml(h.event)}</code>
                <span class="px-1.5 py-0.5 rounded text-[10px] ${h.modify
                    ? 'bg-amber-50 text-amber-600 dark:bg-amber-900/20 dark:text-amber-400'
                    : 'bg-slate-100 text-slate-500 dark:bg-white/10 dark:text-slate-400'}">${escapeHtml(t(h.modify ? 'plugin_hook_modify' : 'plugin_hook_observe'))}</span>
                ${h.channel ? `<span class="text-slate-400 dark:text-slate-500">${escapeHtml(t('plugin_hook_channel').replace('{name}', () => h.channel))}</span>` : ''}
            </div>
            <p class="text-slate-400 dark:text-slate-500 mt-0.5">${PLUGIN_EVENT_KEYS[h.event] ? `${escapeHtml(t(PLUGIN_EVENT_KEYS[h.event]))} &rarr; ` : ''}<code>${escapeHtml(h.handler)}</code></p>
        </li>`).join('')}</ul>`;
}

function pluginProvidesHtml(plugin) {
    const rows = Object.keys(PLUGIN_KIND_KEYS).map(kind => {
        const value = plugin.provides[kind];
        // Skill folders are only counted.
        const text = Array.isArray(value) ? value.join(', ') : String(value || '');
        return text && `<div class="flex gap-2 text-xs">
            <dt class="w-28 flex-shrink-0 text-slate-400 dark:text-slate-500">${escapeHtml(t(PLUGIN_KIND_KEYS[kind]))}</dt>
            <dd class="min-w-0 break-words font-mono text-slate-600 dark:text-slate-300">${escapeHtml(text)}</dd></div>`;
    }).filter(Boolean);
    return rows.length ? `<dl class="space-y-1">${rows.join('')}</dl>` : pluginNote('plugin_provides_none');
}

function pluginFieldText(field) {
    if (field.secret || field.value === null || field.value === undefined) return '';
    return field.type === 'json' ? JSON.stringify(field.value, null, 2)
        : typeof field.value === 'object' ? JSON.stringify(field.value) : String(field.value);
}

function pluginConfigHtml(plugin) {
    return `<div class="space-y-4">${plugin.config.map((field, i) => {
        const id = `plugin-config-${i}`;
        const attrs = `id="${id}" data-plugin-field="${i}"`;
        let input;
        if (field.type === 'boolean' && !field.secret) {
            input = `<input type="checkbox" ${attrs} class="w-4 h-4 cursor-pointer" ${field.value ? 'checked' : ''}>`;
        } else if (field.type === 'json' && !field.secret) {
            input = `<textarea ${attrs} rows="4" class="cap-input cap-input-mono resize-y" spellcheck="false">${escapeHtml(pluginFieldText(field))}</textarea>`;
        } else {
            const numeric = !field.secret && (field.type === 'integer' || field.type === 'number');
            input = `<input type="${field.secret ? 'password' : numeric ? 'number' : 'text'}" ${numeric ? 'step="any"' : ''} ${attrs}
                class="cap-input" autocomplete="${field.secret ? 'new-password' : 'off'}" spellcheck="false"
                ${field.secret ? `placeholder="${escapeHtml(t(field.is_set ? 'plugin_secret_set' : 'plugin_secret_unset'))}"` : ''}
                value="${escapeHtml(pluginFieldText(field))}">`;
        }
        return `<div>
            <div class="flex items-center justify-between gap-2">
                <label class="cap-label" for="${id}">${escapeHtml(field.title || field.key)}
                    ${field.title ? `<code class="ml-1 text-[11px] text-slate-400 dark:text-slate-500">${escapeHtml(field.key)}</code>` : ''}</label>
                ${field.overridden ? `<button type="button" data-plugin-reset="${i}" class="cap-link-btn !py-0.5">${escapeHtml(t('plugin_config_default'))}</button>` : ''}
            </div>
            ${input}
            ${field.description ? `<p class="text-xs text-slate-400 dark:text-slate-500 mt-1">${escapeHtml(field.description)}</p>` : ''}
        </div>`;
    }).join('')}${plugin.enabled ? pluginNote('plugin_config_restart') : ''}</div>`;
}

function renderPluginDetail() {
    const plugin = pluginDetail;
    document.getElementById('plugin-detail-title').textContent = plugin.name;
    document.getElementById('plugin-detail-meta').textContent = [
        plugin.id, plugin.version, plugin.author, plugin.builtin ? t('plugin_builtin') : '',
    ].filter(Boolean).join(' · ');
    document.getElementById('plugin-detail-switch').replaceChildren(pluginSwitch(plugin));
    document.getElementById('plugin-detail-remove').classList.toggle('hidden', plugin.builtin);
    document.getElementById('plugin-detail-reload').classList.toggle('hidden', !plugin.enabled);
    document.getElementById('plugin-detail-save').classList.toggle('hidden', !plugin.config.length);

    const body = document.getElementById('plugin-detail-body');
    body.innerHTML = [
        plugin.description ? `<p class="text-sm text-slate-500 dark:text-slate-400">${escapeHtml(plugin.description)}</p>` : '',
        plugin.error ? `<div class="cap-result fail break-words">${escapeHtml(plugin.error)}</div>` : '',
        plugin.new_permissions.length ? `<div class="cap-result info">${escapeHtml(
            t('plugin_changed_on_disk').replace('{list}', () => plugin.new_permissions.join(', ')))}</div>` : '',
        pluginSection('plugin_section_permissions', pluginPermissionsHtml(plugin)),
        pluginSection('plugin_section_hooks', pluginHooksHtml(plugin)),
        plugin.enabled ? pluginSection('plugin_section_provides', pluginProvidesHtml(plugin)) : '',
        plugin.config.length ? pluginSection('plugin_section_config', pluginConfigHtml(plugin)) : '',
        pluginSection('plugin_section_source', `
            <div id="plugin-source-files" class="flex flex-wrap gap-1 mb-2"></div>
            <p id="plugin-source-note" class="hidden text-xs text-slate-400 dark:text-slate-500 mb-1"></p>
            <pre id="plugin-source-text" class="hidden cap-input cap-input-mono overflow-auto max-h-80 whitespace-pre"></pre>`),
    ].join('');
    body.querySelectorAll('[data-plugin-reset]').forEach(btn => {
        btn.onclick = () => savePluginConfig(plugin.config[Number(btn.dataset.pluginReset)].key);
    });
    loadPluginSource(plugin);
}

/** The values the form changed, or an Error naming the field that does not parse. */
function readPluginConfig(fields, inputOf) {
    const values = {};
    fields.forEach((field, i) => {
        const input = inputOf(i);
        if (field.type === 'boolean' && !field.secret) {
            if (input.checked !== !!field.value) values[field.key] = input.checked;
            return;
        }
        // An untouched field stays on its default, and an empty secret means
        // "keep it": its value never reached this page.
        if (input.value === pluginFieldText(field)) return;
        if (field.type === 'string') {
            values[field.key] = input.value;
            return;
        }
        try {
            values[field.key] = JSON.parse(input.value);
        } catch (_) {
            throw new Error(t('plugin_config_invalid').replace('{name}', () => field.title || field.key));
        }
    });
    return values;
}

async function savePluginConfig(resetKey, permissions = []) {
    const plugin = pluginDetail;
    let body;
    if (resetKey) {
        body = { reset: [resetKey], permissions };
    } else {
        try {
            const values = readPluginConfig(plugin.config, i => document.getElementById(`plugin-config-${i}`));
            if (!Object.keys(values).length) return;
            body = { values, permissions };
        } catch (err) {
            _wsToast(err.message);
            return;
        }
    }
    const saved = await sendPluginChange(pluginUrl(plugin.id, 'config'), body, 'PUT', current => {
        askPluginPermissions(current, 'plugin_reload_title', 'plugin_reload',
            approved => savePluginConfig(resetKey, approved));
    });
    if (saved) _wsToast(t('plugin_config_saved'));
}

async function loadPluginSource(plugin, path) {
    const stale = () => pluginDetail !== plugin;
    const read = async (query) => {
        const data = await (await fetch(pluginUrl(plugin.id, 'source') + query)).json();
        if (data.status !== 'success') throw new Error(data.message || t('plugin_action_failed'));
        return data;
    };
    const showNote = (text) => {
        const note = document.getElementById('plugin-source-note');
        note.textContent = text;
        note.classList.toggle('hidden', !text);
    };
    try {
        const filesEl = document.getElementById('plugin-source-files');
        if (!path) {
            const { files } = await read('');
            if (stale()) return;
            files.forEach(file => {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.dataset.path = file;
                btn.className = 'cap-tab !px-2 !py-1 !text-xs font-mono';
                btn.textContent = file;
                btn.onclick = () => loadPluginSource(plugin, file);
                filesEl.appendChild(btn);
            });
            path = files.includes(plugin.entry) ? plugin.entry : files[0];
            if (!path) return;
        }
        filesEl.dataset.current = path;
        const file = await read(`?path=${encodeURIComponent(path)}`);
        // A slower answer for a file clicked earlier must not replace this one.
        if (stale() || filesEl.dataset.current !== path) return;
        filesEl.querySelectorAll('button').forEach(btn => btn.classList.toggle('active', btn.dataset.path === path));
        const text = document.getElementById('plugin-source-text');
        text.textContent = file.content;
        text.classList.remove('hidden');
        showNote(file.truncated ? t('plugin_source_truncated') : '');
    } catch (err) {
        if (!stale()) showNote(err.message);
    }
}
