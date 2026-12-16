import { createSystem, defaultConfig, defineConfig } from '@chakra-ui/react';

const config = defineConfig({
    theme: {
        tokens: {
            fonts: {
                body: { value: "system-ui, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif" },
                heading: { value: "system-ui, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif" },
                mono: { value: "ui-monospace, 'Cascadia Code', Consolas, monospace" },
            },
        },
    },
    globalCss: {
        'html, body': { minHeight: '100%' },
    },
});

export const system = createSystem(defaultConfig, config);
