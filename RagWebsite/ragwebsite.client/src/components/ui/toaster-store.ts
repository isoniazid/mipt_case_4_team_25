import { createToaster } from '@chakra-ui/react';

export const toaster = createToaster({ placement: 'bottom-end', pauseOnPageIdle: true });

export function showError(error: unknown) {
    toaster.create({
        type: 'error',
        title: 'Ошибка',
        description: error instanceof Error ? error.message : String(error),
        closable: true,
    });
}
