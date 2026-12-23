"use client";

import { ArrowLeftOutlined, ReloadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  List,
  Space,
  Spin,
  Tag,
  Timeline,
  Typography,
} from "antd";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { StatusTag } from "@/components/StatusTag";
import { FirmwareReportCard } from "@/components/FirmwareReport";
import { api, describeError } from "@/lib/api";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { JobArtifact, JobDetail, JobEvent } from "@/lib/types";

const TERMINAL = new Set(["succeeded", "failed", "canceled", "timeout"]);

export default function JobDetailPage() {
  const params = useParams<{ id: string }>();
  const jobId = params.id;
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [sseWarning, setSseWarning] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [archivedAssets, setArchivedAssets] = useState<Record<string, string>>({});

  const loadArchived = useCallback(async () => {
    const mapping: Record<string, string> = {};
    let offset = 0;
    for (;;) {
      const data = await api.listAssets({ sourceJobId: jobId, limit: 100, offset });
      for (const asset of data.items) {
        if (asset.source_artifact_id) {
          mapping[asset.source_artifact_id] = asset.id;
        }
      }
      offset += data.items.length;
      if (data.items.length === 0 || offset >= data.total) {
        break;
      }
    }
    setArchivedAssets(mapping);
  }, [jobId]);

  const refresh = useCallback(async () => {
    try {
      const [current] = await Promise.all([api.getJob(jobId), loadArchived()]);
      setDetail(current);
      setError(null);
      return current;
    } catch (err) {
      setError(describeError(err));
      return null;
    }
  }, [jobId, loadArchived]);

  useEffect(() => {
    let alive = true;
    let source: EventSource | null = null;

    const start = async () => {
      try {
        const [current, history] = await Promise.all([
          api.getJob(jobId),
          api.jobEvents(jobId),
          loadArchived(),
        ]);
        if (!alive) {
          return;
        }
        setDetail(current);
        setEvents(history);
        const cursor = history.length > 0 ? history[history.length - 1].id : 0;
        source = new EventSource(`/api/v1/jobs/${jobId}/events?cursor=${cursor}`);
        source.addEventListener("log", (event) => {
          try {
            const payload = JSON.parse((event as MessageEvent<string>).data) as JobEvent;
            setEvents((prev) =>
              prev.some((item) => item.id === payload.id) ? prev : [...prev, payload],
            );
            setSseWarning(null);
          } catch {
            // 忽略无法解析的事件
          }
        });
        source.addEventListener("done", () => {
          source?.close();
          void refresh();
        });
        source.onerror = () => {
          setSseWarning("SSE 连接中断，浏览器会自动重连；也可用刷新按钮手动同步。");
        };
      } catch (err) {
        if (alive) {
          setError(describeError(err));
        }
      }
    };

    void start();
    return () => {
      alive = false;
      source?.close();
    };
  }, [jobId, refresh, loadArchived]);

  const cancel = async () => {
    setBusy(true);
    try {
      await api.cancelJob(jobId);
      setNotice("已提交取消请求");
      await refresh();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const archive = async (artifact: JobArtifact) => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.archiveJob(jobId, [artifact.id]);
      const asset = result.assets[0];
      setNotice(
        result.deduplicated > 0
          ? `该产物已归档过，资料条目：${asset.title}`
          : `已归档到资料库：${asset.title}`,
      );
      await refresh();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const archiveAll = async () => {
    if (!detail || detail.artifacts.length === 0) {
      return;
    }
    setBusy(true);
    try {
      const result = await api.archiveJob(jobId);
      setNotice(`已归档 ${result.created} 个产物（重复 ${result.deduplicated} 个）`);
      await refresh();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  if (!detail) {
    return (
      <div style={{ padding: 48, textAlign: "center" }}>
        {error ? <Alert type="error" showIcon message={error} /> : <Spin />}
      </div>
    );
  }

  const terminal = TERMINAL.has(detail.status);
  const archivedMap = archivedAssets;

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space>
          <Link href="/jobs">
            <Button icon={<ArrowLeftOutlined />}>任务列表</Button>
          </Link>
          <Typography.Title level={4} style={{ margin: 0 }}>
            任务 {detail.id.slice(0, 8)}
          </Typography.Title>
          <StatusTag status={detail.status} />
        </Space>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void refresh()}>
            刷新
          </Button>
          <Button danger disabled={terminal} loading={busy} onClick={() => void cancel()}>
            取消任务
          </Button>
        </Space>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}
      {notice ? (
        <Alert type="success" showIcon message={notice} closable onClose={() => setNotice(null)} />
      ) : null}
      {sseWarning ? (
        <Alert
          type="warning"
          showIcon
          message={sseWarning}
          closable
          onClose={() => setSseWarning(null)}
        />
      ) : null}

      <Card title="任务信息">
        <Descriptions column={2} size="small">
          <Descriptions.Item label="工具">{detail.tool_name}</Descriptions.Item>
          <Descriptions.Item label="模块">{detail.module}</Descriptions.Item>
          <Descriptions.Item label="创建">{formatDateTime(detail.created_at)}</Descriptions.Item>
          <Descriptions.Item label="结束">{formatDateTime(detail.finished_at)}</Descriptions.Item>
          <Descriptions.Item label="参数" span={2}>
            <Typography.Text code>{JSON.stringify(detail.params)}</Typography.Text>
          </Descriptions.Item>
          {detail.error_message ? (
            <Descriptions.Item label="错误" span={2}>
              <Typography.Text type="danger">{detail.error_message}</Typography.Text>
            </Descriptions.Item>
          ) : null}
        </Descriptions>
      </Card>

      {detail.tool_name === "firmware-extract" ? <FirmwareReportCard job={detail} /> : null}

      <Card size="small" title="输入">
        <List
          size="small"
          dataSource={detail.inputs}
          locale={{ emptyText: "无输入" }}
          renderItem={(item) => (
            <List.Item>
              <Space direction="vertical" size={0}>
                <Typography.Text>{item.filename}</Typography.Text>
                <Typography.Text type="secondary">
                  {formatBytes(item.size)} · sha256 {item.sha256.slice(0, 16)}…
                </Typography.Text>
              </Space>
            </List.Item>
          )}
        />
      </Card>

      <Card
        size="small"
        title="产物"
        extra={
          <Button
            size="small"
            type="primary"
            loading={busy}
            disabled={detail.artifacts.length === 0}
            onClick={() => void archiveAll()}
          >
            全部归档到资料库
          </Button>
        }
      >
        <List
          size="small"
          dataSource={detail.artifacts}
          locale={{ emptyText: "暂无产物" }}
          renderItem={(artifact) => {
            const assetId = archivedMap[artifact.id];
            return (
              <List.Item
                actions={[
                  <a key="download" href={artifact.download_url}>
                    下载
                  </a>,
                  assetId ? (
                    <Link key="asset" href={`/library/${assetId}`}>
                      资料库条目
                    </Link>
                  ) : (
                    <Button
                      key="archive"
                      type="link"
                      size="small"
                      onClick={() => void archive(artifact)}
                    >
                      归档
                    </Button>
                  ),
                ]}
              >
                <Space direction="vertical" size={0}>
                  <Typography.Text>{artifact.name}</Typography.Text>
                  <Typography.Text type="secondary">
                    {formatBytes(artifact.size)} · {artifact.mime} · sha256{" "}
                    {artifact.sha256.slice(0, 12)}…
                  </Typography.Text>
                </Space>
              </List.Item>
            );
          }}
        />
      </Card>

      <Card
        size="small"
        title="执行日志（SSE）"
        extra={<Typography.Text type="secondary">实时推送 · 共 {events.length} 条</Typography.Text>}
      >
        {events.length === 0 ? (
          <Empty description="暂无日志" />
        ) : (
          <Timeline
            items={events.map((event) => ({
              color:
                event.level === "error"
                  ? "red"
                  : event.level === "warning"
                    ? "orange"
                    : "blue",
              children: (
                <Space direction="vertical" size={2}>
                  <Typography.Text style={{ whiteSpace: "pre-wrap" }}>
                    {event.message}
                  </Typography.Text>
                  <Typography.Text type="secondary">
                    {formatDateTime(event.ts)} · {event.level}
                  </Typography.Text>
                </Space>
              ),
            }))}
          />
        )}
      </Card>

      <Tag color="blue">manifest 驱动执行（schema v1）</Tag>
    </Space>
  );
}
