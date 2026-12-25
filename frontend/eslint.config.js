// C3 lint 强制：ESLint 9 flat config（TS 推荐规则 + Prettier 关闭格式冲突）
// 用法：npm run lint（检查） / npm run lint:fix（自动修）
import js from '@eslint/js'
import tseslint from 'typescript-eslint'
import prettierConfig from 'eslint-config-prettier'

export default tseslint.config(
  {
    ignores: ['dist/**', 'node_modules/**', '*.config.ts'],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  prettierConfig,
  {
    rules: {
      // 项目现实：React 页面大量 any（后端形状即文档），不为此把红海
      '@typescript-eslint/no-explicit-any': 'off',
      // 未用变量：警告即可，不卡 CI（auto-fix 可清）
      '@typescript-eslint/no-unused-vars': ['warn', { argsIgnorePattern: '^_' }],
      'no-empty': ['error', { allowEmptyCatch: true }],
    },
  },
)
