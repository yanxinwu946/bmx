import preact from '@preact/preset-vite';
import { readFileSync } from 'node:fs';
import { defineConfig } from 'wxt';

// 固定公钥 → 固定扩展 ID（llgnmciodbcclhnjhoflcinjcmiimeaj），
// 重装、换机器都是同一个身份，调试页也能直接用固定地址打开。
const key = readFileSync(new URL('./key.pub', import.meta.url), 'utf-8').trim();

export default defineConfig({
  manifestVersion: 3,
  vite: () => ({ plugins: [preact()] }),
  manifest: (env) => ({
    // Chrome 用公钥固定扩展 ID；Firefox 不认 key，改用 gecko.id（MV3 必填）
    ...(env.browser === 'firefox'
      ? {
          browser_specific_settings: {
            gecko: {
              id: 'bmx@yanxinwu946.github.io',
              strict_min_version: '142.0',
              data_collection_permissions: { required: ['none'] },
            },
          },
        }
      : { key, minimum_chrome_version: '116' }),
    default_locale: 'zh_CN',
    name: '__MSG_extName__',
    description: '__MSG_extDesc__',
    version: '0.1.0',

    // 只申请书签与存储；网络权限按地址范围最小化
    permissions: ['bookmarks', 'storage'],
    host_permissions: ['http://127.0.0.1/*', 'http://localhost/*'],
    // 用户把服务挪到别的地址（另一台机器 / 局域网）时，才在设置页按需申请
    optional_host_permissions: ['http://*/*', 'https://*/*'],

    action: {
      default_title: '__MSG_actionTitle__',
      default_icon: {
        16: 'icon/16.png',
        32: 'icon/32.png',
        48: 'icon/48.png',
        128: 'icon/128.png',
      },
    },

    // 快捷键直接唤起面板（_execute_action 需要 Chrome 114+）
    commands: {
      _execute_action: {
        suggested_key: { default: 'Ctrl+Shift+B', mac: 'Command+Shift+B' },
        description: '__MSG_actionTitle__',
      },
    },

    // 设置页内容较多，放标签页里打开更舒服
    options_ui: { open_in_tab: true },
  }),
});
