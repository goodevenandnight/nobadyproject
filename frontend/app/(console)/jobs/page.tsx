"use client";

import { ReloadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  List,
  Select,
  Space,
  Table,
  Tag,
  Timeline,
  Typography,
} from "antd";
import { useCallback, useEffect, useState } from "react";

import { StatusTag } from "@/components/StatusTag";
import { api, describeError } from "@/lib/api";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { Job, JobDetail, JobEvent } from "@/lib/types";

const STATUS_OPTIONS = [
  { value: "", label: "全部状态" },
  { value: "queued", label: "排队中" },
  { value: "running", label: "执行中" },
  { value: "succeeded", label: "成功" },
  { value: "failed", label: "失败" },
  { value: "canceled", label: "已取消" },
  { value: "timeout", label: "超时" },
];

export default function JobsPage() {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.listJobs(status || undefined, 50);
      setJobs(data.items);
      setTotal(data.total);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [status]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      void load();
    }, 3000);
    return () => clearInterval(timer);
  }, [load]);

  const openDetail = async (job: Job) => {
    setDrawerOpen(true);
    setDetail(null);
    setEvents([]);
    try {
      const [jobDetail, history] = await Promise.all([api.getJob(job.id), api.jobEvents(job.id)]);
      setDetail(jobDetail);
      setEvents(history);
    } catch (err) {
      setError(describeError(err));
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            任务
          </Typography.Title>
          <Typography.Text type="secondary">
            队列状态以 Postgres jobs 表为准，SSE 事件流地址：
            <Typography.Text code>/api/v1/jobs/&#123;id&#125;/events</Typography.Text>
          </Typography.Text>
        </Space>
        <Space>
          <Select
            value={status}
            options={STATUS_OPTIONS}
            onChange={(value) => setStatus(value)}
            style={{ width: 140 }}
          />
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            刷新
          </Button>
        </Space>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}

      <Card
        title={`任务列表（共 ${total} 条）`}
        extra={<Typography.Text type="secondary">每 3 秒自动刷新</Typography.Text>}
      >
        <Table<Job>
          size="small"
          rowKey="id"
          dataSource={jobs}
          pagination={false}
          locale={{ emptyText: <Empty description="暂无任务" /> }}
          columns={[
            {
              title: "任务",
              dataIndex: "id",
              width: 110,
              render: (value: string) => <Typography.Text code>{value.slice(0, 8)}</Typography.Text>,
            },
            { title: "工具", dataIndex: "tool_name", width: 140 },
            {
              title: "状态",
              dataIndex: "status",
              width: 100,
              render: (value: string) => <StatusTag status={value} />,
            },
            {
              title: "错误",
              dataIndex: "error_message",
              ellipsis: true,
              render: (value: string | null) =>
                value ? <Typography.Text type="danger">{value}</Typography.Text> : "-",
            },
            {
              title: "创建时间",
              dataIndex: "created_at",
              width: 180,
              render: (value: string) => formatDateTime(value),
            },
            {
              title: "操作",
              width: 90,
              render: (_, record) => (
                <Button type="link" size="small" onClick={() => void openDetail(record)}>
                  详情
                </Button>
              ),
            },
          ]}
        />
      </Card>

      <Drawer
        title={detail ? `任务 ${detail.id.slice(0, 8)}` : "任务详情"}
        width={560}
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        destroyOnHidden
      >
        {detail ? (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Descriptions column={1} size="small" bordered>
              <Descriptions.Item label="状态">
                <StatusTag status={detail.status} />
              </Descriptions.Item>
              <Descriptions.Item label="工具">{detail.tool_name}</Descriptions.Item>
              <Descriptions.Item label="参数">
                <Typography.Text code>{JSON.stringify(detail.params)}</Typography.Text>
              </Descriptions.Item>
              <Descriptions.Item label="创建">{formatDateTime(detail.created_at)}</Descriptions.Item>
              <Descriptions.Item label="开始">{formatDateTime(detail.started_at)}</Descriptions.Item>
              <Descriptions.Item label="结束">{formatDateTime(detail.finished_at)}</Descriptions.Item>
              {detail.error_message ? (
                <Descriptions.Item label="错误">
                  <Typography.Text type="danger">{detail.error_message}</Typography.Text>
                </Descriptions.Item>
              ) : null}
            </Descriptions>

            <Card size="small" title="输入">
              {detail.inputs.length === 0 ? (
                <Typography.Text type="secondary">无</Typography.Text>
              ) : (
                <List
                  size="small"
                  dataSource={detail.inputs}
                  renderItem={(item) => (
                    <List.Item>
                      <Space direction="vertical" size={0} style={{ width: "100%" }}>
                        <Typography.Text>{item.filename}</Typography.Text>
                        <Typography.Text type="secondary">
                          {formatBytes(item.size)} · sha256 {item.sha256.slice(0, 16)}…
                        </Typography.Text>
                      </Space>
                    </List.Item>
                  )}
                />
              )}
            </Card>

            <Card size="small" title="产物">
              {detail.artifacts.length === 0 ? (
                <Typography.Text type="secondary">暂无产物</Typography.Text>
              ) : (
                <List
                  size="small"
                  dataSource={detail.artifacts}
                  renderItem={(artifact) => (
                    <List.Item
                      actions={[
                        <a key="download" href={artifact.download_url}>
                          下载
                        </a>,
                      ]}
                    >
                      <Space direction="vertical" size={0}>
                        <Typography.Text>{artifact.name}</Typography.Text>
                        <Typography.Text type="secondary">
                          {formatBytes(artifact.size)} · {artifact.mime}
                        </Typography.Text>
                      </Space>
                    </List.Item>
                  )}
                />
              )}
            </Card>

            <Card size="small" title="执行日志">
              {events.length === 0 ? (
                <Typography.Text type="secondary">暂无日志</Typography.Text>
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
                        <Typography.Text>{event.message}</Typography.Text>
                        <Typography.Text type="secondary">
                          {formatDateTime(event.ts)} · {event.level}
                        </Typography.Text>
                      </Space>
                    ),
                  }))}
                />
              )}
            </Card>

            {detail.tool_name ? (
              <Tag color="blue">manifest 驱动执行（schema v1）</Tag>
            ) : null}
          </Space>
        ) : (
          <Empty description="加载中" />
        )}
      </Drawer>
    </Space>
  );
}
