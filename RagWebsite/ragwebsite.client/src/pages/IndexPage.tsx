import { Alert, Badge, Button, Card, Field, Flex, Heading, Input, Link, SimpleGrid, Stack, Table, Text } from '@chakra-ui/react';
import { useCallback, useEffect, useState } from 'react';
import { LuRefreshCw } from 'react-icons/lu';
import { api } from '../api';
import type { DocumentIssue, DocumentSummary, Health, IndexResult } from '../api';
import { showError } from '../components/ui/toaster-store';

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
    const [documents, setDocuments] = useState<DocumentSummary[]>([]);
    const [issues, setIssues] = useState<DocumentIssue[]>([]);

    const load = useCallback(
        () =>
            Promise.all([api.documents(), api.issues()])
                .then(([d, i]) => {
                    setDocuments(d);
                    setIssues(i);
                })
                .catch(showError),
        [],
    );

    useEffect(() => {
        void load();
    }, [load, health?.indexed_at]);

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
                <Stat
                    label="Построен"
                    value={health?.indexed_at ? new Date(health.indexed_at).toLocaleString('ru-RU') : 'нет индекса'}
                />
                <Stat
                    label="Поиск по умолчанию"
                    value={health ? `${health.retriever}${health.embeddings_in_index ? '' : ' (только BM25)'}` : '—'}
                />
                <Stat label="LLM" value={health?.llm_configured ? health.llm_model : 'не подключена'} />
                <Stat label="Эмбеддинги" value={health?.embeddings_in_index ? 'в индексе' : health?.embeddings_configured ? 'настроены, нужна переиндексация' : 'не настроены'} />
                <Stat label="Внешний источник" value={health?.external_enabled ? 'включён' : 'выключен'} />
                <Stat label="Папка документов" value={health?.data_dir ?? '—'} hint={health?.data_dir ?? ''} />
            </SimpleGrid>

            <Card.Root>
                <Card.Body>
                    <Stack gap="3">
                        <Heading size="md">Переиндексация</Heading>
                        <Text fontSize="sm" color="fg.muted">
                            Полностью перечитывает все .docx из папки. Путь — внутри контейнера (в Docker это
                            {' '}<code>/data/documents</code>); пустое поле — папка из DATA_DIR.
                        </Text>
                        <Flex gap="3" align="flex-end" wrap="wrap">
                            <Field.Root flex="1" minW="64">
                                <Field.Label fontSize="xs">data_dir (необязательно)</Field.Label>
                                <Input size="sm" value={dataDir} onChange={e => setDataDir(e.target.value)} placeholder={health?.data_dir ?? ''} />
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
                                            ? `Готово: ${result.documents_indexed} из ${result.files_found} файлов .docx, ${result.chunks_indexed} фрагментов за ${result.elapsed_sec} с`
                                            : 'Индексация не удалась'}
                                    </Alert.Title>
                                    {result.error_message && <Alert.Description>{result.error_message}</Alert.Description>}
                                    {result.status === 'ok' && (
                                        <Alert.Description>
                                            Эмбеддинги: {result.embeddings_built ? 'построены' : 'нет (работает BM25)'}; замечаний: {result.issues.length}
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

            <Stack gap="3">
                <Heading size="md">Документы ({documents.length})</Heading>
                {documents.length === 0 ? (
                    <Text color="fg.muted">Индекс пуст.</Text>
                ) : (
                    <Table.ScrollArea borderWidth="1px" rounded="md" bg="bg" maxH="xl">
                        <Table.Root size="sm" stickyHeader>
                            <Table.Header>
                                <Table.Row>
                                    <Table.ColumnHeader>doc_id</Table.ColumnHeader>
                                    <Table.ColumnHeader>Название</Table.ColumnHeader>
                                    <Table.ColumnHeader textAlign="end">Фрагментов</Table.ColumnHeader>
                                    <Table.ColumnHeader textAlign="end">Символов</Table.ColumnHeader>
                                </Table.Row>
                            </Table.Header>
                            <Table.Body>
                                {documents.map(d => (
                                    <Table.Row key={d.doc_id}>
                                        <Table.Cell fontFamily="mono" fontSize="xs" whiteSpace="nowrap">
                                            <Link href={`/api/documents/${encodeURIComponent(d.doc_id)}/chunks`} target="_blank" color="blue.fg">
                                                {d.doc_id}
                                            </Link>
                                        </Table.Cell>
                                        <Table.Cell fontSize="sm">{d.title}</Table.Cell>
                                        <Table.Cell textAlign="end" fontVariantNumeric="tabular-nums">{d.chunks}</Table.Cell>
                                        <Table.Cell textAlign="end" fontVariantNumeric="tabular-nums">{d.characters.toLocaleString('ru-RU')}</Table.Cell>
                                    </Table.Row>
                                ))}
                            </Table.Body>
                        </Table.Root>
                    </Table.ScrollArea>
                )}
            </Stack>
        </Stack>
    );
}
