"use client";

import { ArrowLeftOutlined, InboxOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Spin,
  Switch,
  Tag,
  Typography,
  Upload,
} from "antd";
import type { UploadFile } from "antd";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { api, describeError } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import type { JsonSchemaProperty, Tool } from "@/lib/types";

const { Dragger } = Upload;

function SchemaField({ name, schema }: { name: string; schema: JsonSchemaProperty }) {
  const label = schema.title ?? name;
  let control: React.ReactNode;
  if (schema.enum?.length) {
    control = (
      <Select
        options={schema.enum.map((value) => ({ value, label: value }))}
        placeholder={schema.description}
      />
    );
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
      valuePropName={schema.type === "boolean" ? "checked" : undefined}
    >
      {control}
    </Form.Item>
  );
}

function buildDefaults(tool: Tool): Record<string, unknown> {
  const defaults: Record<string, unknown> = {};
  for (const [name, schema] of Object.entries(tool.params.properties ?? {})) {
    if (schema.default !== undefined) {
      defaults[name] = schema.default;
    }
  }
  return defaults;
}

export default function ToolRunPage() {
  const params = useParams<{ tool: string }>();
  const router = useRouter();
  const [form] = Form.useForm();
  const [tool, setTool] = useState<Tool | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [submitting, setSubmitting] = useState(false);

  const toolName = params.tool;

  useEffect(() => {
    let alive = true;
    api
      .listTools()
      .then((tools) => {
        if (!alive) {
          return;
        }
        setTool(tools.find((item) => item.name === toolName) ?? null);
      })
      .catch((err) => {
        if (alive) {
          setError(describeError(err));
        }
      })
      .finally(() => {
        if (alive) {
          setLoading(false);
        }
      });
    return () => {
      alive = false;
    };
  }, [toolName]);

  const submit = async () => {
    if (!tool) {
      return;
    }
    const file = fileList[0]?.originFileObj as File | undefined;
    if (!file) {
      setError("请选择输入文件");
      return;
    }
    const maxSize = tool.inputs[0]?.max_size;
    if (maxSize && file.size > maxSize) {
      setError(`文件超过工具上限（${formatBytes(maxSize)}）`);
      return;
    }
    try {
      const values = await form.validateFields();
      setSubmitting(true);
      setError(null);
      const job = await api.createJob(tool.name, values, file);
      router.push(`/jobs/${job.id}`);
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

  if (!tool) {
    return (
      <Alert
        type="warning"
        showIcon
        message={`工具不存在或未启用：${toolName}`}
        action={
          <Link href="/toolbox">
            <Button size="small">返回工具箱</Button>
          </Link>
        }
      />
    );
  }

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space>
        <Link href="/toolbox">
          <Button icon={<ArrowLeftOutlined />}>工具箱</Button>
        </Link>
        <Typography.Title level={4} style={{ margin: 0 }}>
          {tool.title}
        </Typography.Title>
        <Tag color="blue">{tool.name}</Tag>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}

      <Card>
        <Descriptions column={2} size="small">
          <Descriptions.Item label="说明" span={2}>
            {tool.description}
          </Descriptions.Item>
          <Descriptions.Item label="镜像">{tool.image}</Descriptions.Item>
          <Descriptions.Item label="网络">{tool.network}</Descriptions.Item>
          <Descriptions.Item label="资源">
            CPU {String(tool.resources.cpu ?? "-")} · 内存 {String(tool.resources.memory ?? "-")} ·
            超时 {String(tool.resources.timeout ?? "-")}s
          </Descriptions.Item>
          <Descriptions.Item label="输入上限">
            {tool.inputs[0]?.max_size ? formatBytes(tool.inputs[0].max_size) : "未声明"}
          </Descriptions.Item>
        </Descriptions>
      </Card>

      <Card title="运行参数">
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          <div>
            <Typography.Text strong>输入文件</Typography.Text>
            <Dragger
              maxCount={1}
              accept={tool.inputs[0]?.accept?.join(",")}
              fileList={fileList}
              beforeUpload={() => false}
              onChange={({ fileList: next }) => setFileList(next.slice(-1))}
              style={{ marginTop: 8 }}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p className="ant-upload-text">点击或拖拽文件到此处</p>
              <Typography.Text type="secondary">
                {tool.inputs[0]?.max_size
                  ? `大小上限 ${formatBytes(tool.inputs[0].max_size)}`
                  : "未声明大小上限"}
              </Typography.Text>
            </Dragger>
          </div>

          <Form form={form} layout="vertical" initialValues={buildDefaults(tool)}>
            {Object.entries(tool.params.properties ?? {}).map(([name, schema]) => (
              <SchemaField key={name} name={name} schema={schema} />
            ))}
          </Form>

          <Space>
            <Button type="primary" loading={submitting} onClick={() => void submit()}>
              提交任务
            </Button>
            <Typography.Text type="secondary">
              提交后跳转任务详情，实时查看日志、固件提取报告与产物下载。
            </Typography.Text>
          </Space>
        </Space>
      </Card>
    </Space>
  );
}
