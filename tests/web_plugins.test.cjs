const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const SOURCE = fs.readFileSync(path.join(__dirname, '..', 'channel/web/static/js/views/plugins.js'), 'utf8');

function setup(answers = []) {
    const sent = [], dialogs = [], toasts = [];
    const message = {};
    const context = vm.createContext({
        document: { getElementById: id => (id === 'confirm-dialog-message' ? message : null) },
        t: key => key,
        escapeHtml: s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;'),
        setButtonBusy() {},
        postJson: async (url, body, method) => { sent.push({ url, body, method }); return answers.shift(); },
        showConfirmDialog: options => dialogs.push(options),
        _wsToast: text => toasts.push(text),
    });
    vm.runInContext(SOURCE, context);
    return { context, sent, dialogs, toasts, message };
}

const plain = value => JSON.parse(JSON.stringify(value));

test('enabling sends exactly the permissions the dialog showed', async () => {
    const s = setup([{ status: 'success' }]);
    s.context.confirmPluginPermissions({ id: 'a', name: 'A', permissions: ['shell', '<b>x'] }, 'enable');
    assert.equal(s.sent.length, 0, 'nothing runs before the owner agrees');
    assert.match(s.message.innerHTML, /shell/);
    assert.match(s.message.innerHTML, /&lt;b>x/);
    await s.dialogs[0].onConfirm();
    assert.deepEqual(plain(s.sent), [{ url: '/api/plugins/a/enable', method: 'POST', body: { permissions: ['shell', '<b>x'] } }]);
});

test('a manifest that asks for more is shown again, not retried silently', async () => {
    const current = { id: 'a', name: 'A', permissions: ['network', 'shell'] };
    const s = setup([
        { status: 'error', code: 'permissions_not_approved', plugin: current },
        { status: 'success' },
    ]);
    await s.context.runPluginAction({ id: 'a' }, 'reload');
    assert.equal(s.sent.length, 1);
    assert.equal(s.dialogs[0].title, 'plugin_reload_title');
    await s.dialogs[0].onConfirm();
    assert.deepEqual(plain(s.sent[1].body), { permissions: ['network', 'shell'] });
});

test('only changed config fields are sent, parsed as their type', () => {
    const { context } = setup();
    const fields = [
        { key: 'name', type: 'string', value: 'x' },
        { key: 'digits', type: 'string', value: '' },
        { key: 'limit', type: 'integer', value: 3 },
        { key: 'strict', type: 'boolean', value: false },
        { key: 'rules', type: 'json', value: ['a'] },
        { key: 'token', type: 'string', secret: true, is_set: true },
    ];
    const inputs = [{ value: 'x' }, { value: '42' }, { value: '5' }, { checked: true }, { value: '["b"]' }, { value: '' }];
    assert.deepEqual(plain(context.readPluginConfig(fields, i => inputs[i])),
        { digits: '42', limit: 5, strict: true, rules: ['b'] });
    inputs[4] = { value: '[b' };
    assert.throws(() => context.readPluginConfig(fields, i => inputs[i]), /plugin_config_invalid/);
});
