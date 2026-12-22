"use client";

import { ReloadOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Empty, Select, Space, Table, Typography } from "antd";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatusTag } from "@/components/StatusTag";
import { api, describeError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Job } from "@/lib/types";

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
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.listJobs(status || undefined, pageSize, (page - 1) * pageSize);
      setJobs(data.items);
      setTotal(data.total);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [status, page]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      void load();
    }, 3000);
    return () => clearInterval(timer);
  }, [load]);

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            任务
          </Typography.Title>
          <Typography.Text type="secondary">
            队列状态以 Postgres jobs 表为准；详情页通过 SSE 实时展示日志与产物。
          </Typography.Text>
        </Space>
        <Space>
          <Select
            value={status}
            options={STATUS_OPTIONS}
            onChange={(value) => {
              setStatus(value);
              setPage(1);
            }}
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
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: false,
            showTotal: (count) => `共 ${count} 条`,
            onChange: (nextPage) => setPage(nextPage),
          }}
          locale={{ emptyText: <Empty description="暂无任务" /> }}
          columns={[
            {
              title: "任务",
              dataIndex: "id",
              width: 110,
              render: (value: string) => (
                <Link href={`/jobs/${value}`}>
                  <Typography.Text code>{value.slice(0, 8)}</Typography.Text>
                </Link>
              ),
            },
            { title: "工具", dataIndex: "tool_name", width: 160 },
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
                <Link href={`/jobs/${record.id}`}>
                  <Button type="link" size="small">
                    详情
                  </Button>
                </Link>
              ),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
