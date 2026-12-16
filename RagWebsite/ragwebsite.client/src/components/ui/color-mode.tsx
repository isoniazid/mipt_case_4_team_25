import { IconButton } from '@chakra-ui/react';
import { ThemeProvider, useTheme } from 'next-themes';
import type { ReactNode } from 'react';
import { LuMoon, LuSun } from 'react-icons/lu';

export function ColorModeProvider({ children }: { children: ReactNode }) {
    return (
        <ThemeProvider attribute="class" disableTransitionOnChange defaultTheme="system" enableSystem>
            {children}
        </ThemeProvider>
    );
}

export function ColorModeButton() {
    const { resolvedTheme, setTheme } = useTheme();
    const isDark = resolvedTheme === 'dark';
    return (
        <IconButton
            aria-label={isDark ? 'Светлая тема' : 'Тёмная тема'}
            title={isDark ? 'Светлая тема' : 'Тёмная тема'}
            variant="ghost"
            size="sm"
            onClick={() => setTheme(isDark ? 'light' : 'dark')}
        >
            {isDark ? <LuSun /> : <LuMoon />}
        </IconButton>
    );
}
