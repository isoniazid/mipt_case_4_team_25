import { Badge, Box, Container, Flex, Heading, Link, Tabs, Text } from '@chakra-ui/react';
import { useCallback, useEffect, useState } from 'react';
import { LuDatabase, LuExternalLink, LuMessageSquareText } from 'react-icons/lu';
import { api } from './api';
import type { Health } from './api';
import { ColorModeButton } from './components/ui/color-mode';
import { AskPage } from './pages/AskPage';
import { IndexPage } from './pages/IndexPage';

const TABS = ['ask', 'index'] as const;
type Tab = (typeof TABS)[number];

function tabFromHash(): Tab {
    const hash = window.location.hash.replace('#', '');
    return (TABS as readonly string[]).includes(hash) ? (hash as Tab) : 'ask';
}

function HealthBadge({ health, error }: { health: Health | null; error: boolean }) {
    if (error) return <Badge colorPalette="red">сервер недоступен</Badge>;
    if (!health) return null;
    if (health.indexing_in_progress) return <Badge colorPalette="orange">индексация…</Badge>;
    if (!health.index_ready) return <Badge colorPalette="orange">индекс не построен</Badge>;
    return (
        <Badge colorPalette="green" title={health.data_dir ?? ''}>
            {health.documents_indexed} док. · {health.chunks_indexed} фрагм.
        </Badge>
    );
}

function App() {
    const [tab, setTab] = useState<Tab>(tabFromHash);
    const [health, setHealth] = useState<Health | null>(null);
    const [healthError, setHealthError] = useState(false);

    const refreshHealth = useCallback(
        () =>
            api.health()
                .then(h => {
                    setHealth(h);
                    setHealthError(false);
                })
                .catch(() => setHealthError(true)),
        [],
    );

    useEffect(() => {
        void refreshHealth();
        const timer = setInterval(() => void refreshHealth(), 10_000);
        return () => clearInterval(timer);
    }, [refreshHealth]);

    useEffect(() => {
        const onHash = () => setTab(tabFromHash());
        window.addEventListener('hashchange', onHash);
        return () => window.removeEventListener('hashchange', onHash);
    }, []);

    const changeTab = (value: string) => {
        setTab(value as Tab);
        history.replaceState(null, '', `#${value}`);
    };

    return (
        <Box minH="100vh" bg="bg.subtle">
            <Box as="header" borderBottomWidth="1px" bg="bg" position="sticky" top="0" zIndex="docked">
                <Container maxW="6xl" py="3">
                    <Flex align="center" gap="3" wrap="wrap">
                        <Heading size="lg" letterSpacing="tight">
                            База знаний
                        </Heading>
                        <Text color="fg.muted" fontSize="sm" display={{ base: 'none', sm: 'block' }}>
                            поиск и ответы с источниками
                        </Text>
                        <HealthBadge health={health} error={healthError} />
                        <Box flex="1" />
                        <Link href="/docs" target="_blank" fontSize="sm" color="fg.muted">
                            API (Swagger) <LuExternalLink />
                        </Link>
                        <Text color="fg.subtle" fontSize="xs" fontVariantNumeric="tabular-nums" title="Версия">
                            v{__APP_VERSION__}
                        </Text>
                        <ColorModeButton />
                    </Flex>
                </Container>
            </Box>

            <Container maxW="6xl" py="6">
                <Tabs.Root value={tab} onValueChange={e => changeTab(e.value)} variant="enclosed" lazyMount>
                    <Tabs.List mb="5">
                        <Tabs.Trigger value="ask">
                            <LuMessageSquareText /> Вопрос
                        </Tabs.Trigger>
                        <Tabs.Trigger value="index">
                            <LuDatabase /> Индекс и документы
                        </Tabs.Trigger>
                    </Tabs.List>
                    <Tabs.Content value="ask">
                        <AskPage health={health} />
                    </Tabs.Content>
                    <Tabs.Content value="index">
                        <IndexPage health={health} onIndexed={refreshHealth} />
                    </Tabs.Content>
                </Tabs.Root>
            </Container>
        </Box>
    );
}

export default App;
