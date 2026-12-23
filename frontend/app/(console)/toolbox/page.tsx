"use client";

import { ReloadOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Empty, Space, Spin, Table, Tag, Typography } from "antd";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatusTag } from "@/components/StatusTag";
import { api, describeError } from "@/lib/api";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { Job, Tool } from "@/lib/types";

export default function ToolboxPage() {
  const [tools, setTools] = useState<Tool[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadJobs = useCallback(async () => {
    try {
      const data = await api.listJobs(undefined, 8);
      setJobs(data.items);
    } catch (err) {
      setError(describeError(err));
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [toolList] = await Promise.all([api.listTools(), loadJobs()]);
      setTools(toolList);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [loadJobs]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      void loadJobs();
    }, 3000);
    return () => clearInterval(timer);
  }, [load, loadJobs]);

  if (loading) {
    return (
      <div style={{ padding: 48, textAlign: "center" }}>
        <Spin />
      </div>
    );
  }

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            工具箱
          </Typography.Title>
          <Typography.Text type="secondary">
            工具由 tool.yaml manifest 注册，运行页按 JSON Schema 自动生成表单（P1：文件哈希、文档转换；P3：固件提取）
          </Typography.Text>
        </Space>
        <Button icon={<ReloadOutlined />} onClick={() => void load()}>
          刷新
        </Button>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}

      {tools.length === 0 ? (
        <Empty description="还没有可用工具（检查 ext/ 目录与 NOBADY_TOOLS_DIR）" />
      ) : (
        <div className="tool-grid">
          {tools.map((tool) => (
            <Card
              key={tool.name}
              title={
                <Space>
                  <span>{tool.title}</span>
                  <Tag color="blue">{tool.category}</Tag>
                </Space>
              }
              extra={
                <Link href={`/toolbox/${tool.name}`}>
                  <Button type="primary" size="small">
                    运行
                  </Button>
                </Link>
              }
            >
              <Typography.Paragraph type="secondary" style={{ minHeight: 44 }}>
                {tool.description}
              </Typography.Paragraph>
              <Space size={[8, 8]} wrap>
                <Tag>{tool.image}</Tag>
                <Tag>CPU {String(tool.resources.cpu ?? "-")}</Tag>
                <Tag>内存 {String(tool.resources.memory ?? "-")}</Tag>
                <Tag>超时 {String(tool.resources.timeout ?? "-")}s</Tag>
                <Tag>网络 {tool.network}</Tag>
                {tool.inputs[0]?.max_size ? (
                  <Tag>上限 {formatBytes(tool.inputs[0].max_size)}</Tag>
                ) : null}
              </Space>
            </Card>
          ))}
        </div>
      )}

      <Card title="最近任务" extra={<Link href="/jobs">查看全部</Link>}>
        <Table<Job>
          size="small"
          rowKey="id"
          dataSource={jobs}
          pagination={false}
          locale={{ emptyText: "暂无任务" }}
          columns={[
            {
              title: "任务",
              dataIndex: "id",
              render: (value: string) => (
                <Link href={`/jobs/${value}`}>
                  <Typography.Text code>{value.slice(0, 8)}</Typography.Text>
                </Link>
              ),
            },
            { title: "工具", dataIndex: "tool_name" },
            {
              title: "状态",
              dataIndex: "status",
              render: (value: string) => <StatusTag status={value} />,
            },
            {
              title: "创建时间",
              dataIndex: "created_at",
              render: (value: string) => formatDateTime(value),
            },
          ]}
        />
      </Card>
    </Space>
  );
}
