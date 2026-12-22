"use client";

import { ReloadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  Typography,
  Upload,
} from "antd";
import type { UploadFile } from "antd";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatusTag } from "@/components/StatusTag";
import { api, describeError } from "@/lib/api";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { Job, JsonSchemaProperty, Tool } from "@/lib/types";

const { Dragger } = Upload;

function SchemaField({
  name,
  schema,
  required,
}: {
  name: string;
  schema: JsonSchemaProperty;
  required: boolean;
}) {
  const label = schema.title ?? name;
  const rules = required ? [{ required: true, message: `请填写${label}` }] : undefined;
  let control: React.ReactNode;

  if (schema.enum?.length) {
    control = <Select options={schema.enum.map((value) => ({ value, label: value }))} />;
  } else if (schema.type === "boolean") {
    control = <Switch />;
  } else if (schema.type === "integer" || schema.type === "number") {
    control = (
      <InputNumber style={{ width: "100%" }} min={schema.minimum} max={schema.maximum} />
    );
  } else {
    control = <Input maxLength={schema.maxLength} />;
  }

  return (
    <Form.Item
      name={name}
      label={label}
      extra={schema.description}
      rules={rules}
      valuePropName={schema.type === "boolean" ? "checked" : undefined}
    >
      {control}
    </Form.Item>
  );
}

export default function ToolboxPage() {
  const [form] = Form.useForm();
  const [tools, setTools] = useState<Tool[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [activeTool, setActiveTool] = useState<Tool | null>(null);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [submitting, setSubmitting] = useState(false);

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

  const openTool = (tool: Tool) => {
    setActiveTool(tool);
    setFileList([]);
    setNotice(null);
    form.resetFields();
  };

  const closeTool = () => {
    setActiveTool(null);
    setFileList([]);
  };

  const submit = async () => {
    if (!activeTool) {
      return;
    }
    const file = fileList[0]?.originFileObj as File | undefined;
    if (!file) {
      setError("请选择输入文件");
      return;
    }
    try {
      const values = await form.validateFields();
      setSubmitting(true);
      setError(null);
      const job = await api.createJob(activeTool.name, values, file);
      setNotice(`任务已提交（${job.id.slice(0, 8)}…），可在下方最近任务查看状态`);
      closeTool();
      await loadJobs();
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div style={{ padding: 48, textAlign: "center" }}>
        <Spin />
      </div>
    );
  }

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }}>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            工具箱
          </Typography.Title>
          <Typography.Text type="secondary">
            工具由 tool.yaml manifest 注册，表单按 JSON Schema 自动生成（P0 示例：文件哈希）
          </Typography.Text>
        </Space>
        <Button icon={<ReloadOutlined />} onClick={() => void load()}>
          刷新
        </Button>
      </Space>

      {error ? (
        <Alert
          type="error"
          showIcon
          message={error}
          closable
          onClose={() => setError(null)}
        />
      ) : null}
      {notice ? (
        <Alert type="success" showIcon message={notice} closable onClose={() => setNotice(null)} />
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
                <Button type="primary" size="small" onClick={() => openTool(tool)}>
                  运行
                </Button>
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
                <Typography.Text code>{value.slice(0, 8)}</Typography.Text>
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

      <Modal
        title={activeTool ? `运行：${activeTool.title}` : "运行工具"}
        open={activeTool !== null}
        onCancel={closeTool}
        onOk={() => void submit()}
        okText="提交任务"
        confirmLoading={submitting}
        destroyOnHidden
      >
        {activeTool ? (
          <Space direction="vertical" size={16} style={{ width: "100%" }}>
            <Typography.Text type="secondary">
              输入参数将按 manifest 校验后交给一次性容器执行。
            </Typography.Text>
            <div>
              <Typography.Text strong>输入文件</Typography.Text>
              <Dragger
                maxCount={1}
                fileList={fileList}
                beforeUpload={() => false}
                onChange={({ fileList: next }) => setFileList(next.slice(-1))}
                style={{ marginTop: 8 }}
              >
                <Typography.Paragraph style={{ marginBottom: 0 }}>
                  点击或拖拽文件到此处
                </Typography.Paragraph>
                <Typography.Text type="secondary">
                  {activeTool.inputs[0]?.max_size
                    ? `大小上限 ${formatBytes(activeTool.inputs[0].max_size)}`
                    : "未声明大小上限"}
                </Typography.Text>
              </Dragger>
            </div>
            <Form form={form} layout="vertical">
              {Object.entries(activeTool.params.properties ?? {}).map(([name, schema]) => (
                <SchemaField
                  key={name}
                  name={name}
                  schema={schema}
                  required={Boolean(activeTool.params.required?.includes(name))}
                />
              ))}
            </Form>
          </Space>
        ) : null}
      </Modal>
    </Space>
  );
}
