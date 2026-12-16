import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { ChakraProvider } from '@chakra-ui/react';
import App from './App.tsx';
import { system } from './theme.ts';
import { ColorModeProvider } from './components/ui/color-mode.tsx';
import { Toaster } from './components/ui/toaster.tsx';

createRoot(document.getElementById('root')!).render(
    <StrictMode>
        <ChakraProvider value={system}>
            <ColorModeProvider>
                <App />
                <Toaster />
            </ColorModeProvider>
        </ChakraProvider>
    </StrictMode>,
);
