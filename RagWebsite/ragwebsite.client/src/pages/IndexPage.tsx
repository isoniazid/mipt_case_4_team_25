import { Alert, Badge, Button, Card, Field, Flex, Heading, Input, SimpleGrid, Stack, Table, Text } from '@chakra-ui/react';
import { useCallback, useEffect, useState } from 'react';
import { LuRefreshCw } from 'react-icons/lu';
import { api } from '../api';
import type { ComponentHealth, DocumentIssue, Health, IndexResult } from '../api';
import { showError } from '../components/ui/toaster-store';

function componentText(c: ComponentHealth | undefined): string {
    if (!c) return '—';
    if (c.status === 'unavailable') return 'недоступен';
    return [c.engine, c.model, c.index_ready === false ? 'индекс не готов' : null].filter(Boolean).join(' · ') || 'ok';
}

function Stat({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
    return (
        <Card.Root size="sm">
            <Card.Body>
                <Text fontSize="xs" color="fg.muted">
                    {label}
                </Text>
                <Text fontSize="lg" fontWeight="semibold" title={hint} truncate>
                    {value}
                </Text>
            </Card.Body>
        </Card.Root>
    );
}

function IssuesTable({ issues }: { issues: DocumentIssue[] }) {
    if (issues.length === 0) return <Text color="fg.muted">Замечаний нет — все файлы прочитаны.</Text>;
    return (
        <Table.ScrollArea borderWidth="1px" rounded="md" bg="bg">
            <Table.Root size="sm">
                <Table.Header>
                    <Table.Row>
                        <Table.ColumnHeader width="28">Уровень</Table.ColumnHeader>
                        <Table.ColumnHeader>Файл</Table.ColumnHeader>
                        <Table.ColumnHeader>Что не так</Table.ColumnHeader>
                    </Table.Row>
                </Table.Header>
                <Table.Body>
                    {issues.map((i, n) => (
                        <Table.Row key={n}>
                            <Table.Cell>
                                <Badge colorPalette={i.severity === 'error' ? 'red' : 'orange'}>
                                    {i.severity === 'error' ? 'ошибка' : 'предупреждение'}
                                </Badge>
                            </Table.Cell>
                            <Table.Cell fontFamily="mono" fontSize="xs">{i.file}</Table.Cell>
                            <Table.Cell fontSize="sm">{i.message}</Table.Cell>
                        </Table.Row>
                    ))}
                </Table.Body>
            </Table.Root>
        </Table.ScrollArea>
    );
}

export function IndexPage({ health, onIndexed }: { health: Health | null; onIndexed: () => void }) {
    const [dataDir, setDataDir] = useState('');
    const [running, setRunning] = useState(false);
    const [result, setResult] = useState<IndexResult | null>(null);
    const [issues, setIssues] = useState<DocumentIssue[]>([]);

    const load = useCallback(
        () =>
            api.issues()
                .then(setIssues)
                .catch(showError),
        [],
    );

    useEffect(() => {
        void load();
    }, [load]);

    const reindex = () => {
        setRunning(true);
        api.reindex(dataDir.trim() || undefined)
            .then(r => {
                setResult(r);
                onIndexed();
                void load();
            })
            .catch(showError)
            .finally(() => setRunning(false));
    };

    return (
        <Stack gap="6">
            <SimpleGrid columns={{ base: 2, md: 4 }} gap="3">
                <Stat label="Документов" value={health?.documents_indexed ?? '—'} />
                <Stat label="Фрагментов" value={health?.chunks_indexed ?? '—'} />
                <Stat label="Поиск по умолчанию" value={health?.retriever ?? '—'} hint={health?.components.retrieval.methods?.join(', ') ?? ''} />
                <Stat label="LLM" value={health?.llm_configured ? health.llm_model : 'не подключена (экстрактивный режим)'} />
                <Stat label="Внешний источник" value={health?.external_enabled ? 'включён' : 'выключен'} />
                <Stat label="Retrieval-сервис" value={componentText(health?.components.retrieval)} hint={health?.components.retrieval.message ?? health?.components.retrieval.url ?? ''} />
                <Stat label="Generation-сервис" value={componentText(health?.components.generation)} hint={health?.components.generation.message ?? health?.components.generation.url ?? ''} />
            </SimpleGrid>

            <Card.Root>
                <Card.Body>
                    <Stack gap="3">
                        <Heading size="md">Переиндексация</Heading>
                        <Text fontSize="sm" color="fg.muted">
                            Полностью перечитывает все .docx из папки (индексирует retrieval-сервис). Путь — внутри контейнера:
                            {' '}<code>/data/documents</code> или <code>/data/host/&lt;подпапка data/&gt;</code>; пустое поле — DATA_DIR.
                        </Text>
                        <Flex gap="3" align="flex-end" wrap="wrap">
                            <Field.Root flex="1" minW="64">
                                <Field.Label fontSize="xs">data_dir (необязательно)</Field.Label>
                                <Input size="sm" value={dataDir} onChange={e => setDataDir(e.target.value)} placeholder="/data/documents" />
                            </Field.Root>
                            <Button onClick={reindex} loading={running} loadingText="Индексирую…" colorPalette="blue">
                                <LuRefreshCw /> Переиндексировать
                            </Button>
                        </Flex>
                        {result && (
                            <Alert.Root status={result.status === 'ok' ? 'success' : 'error'}>
                                <Alert.Indicator />
                                <Alert.Content>
                                    <Alert.Title>
                                        {result.status === 'ok'
                                            ? `Готово: ${result.documents_indexed} документов, ${result.chunks_indexed} фрагментов за ${result.elapsed_sec} с`
                                            : 'Индексация не удалась'}
                                    </Alert.Title>
                                    {result.error_message && <Alert.Description>{result.error_message}</Alert.Description>}
                                    {result.status === 'ok' && (
                                        <Alert.Description>
                                            Замечаний: {result.issues.length}
                                        </Alert.Description>
                                    )}
                                </Alert.Content>
                            </Alert.Root>
                        )}
                    </Stack>
                </Card.Body>
            </Card.Root>

            <Stack gap="3">
                <Heading size="md">Отчёт об ошибках в документах ({issues.length})</Heading>
                <IssuesTable issues={issues} />
            </Stack>

        </Stack>
    );
}
