"use client";

import { InboxOutlined, ReloadOutlined, UploadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  Upload,
} from "antd";
import type { UploadFile } from "antd";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { api, describeError } from "@/lib/api";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { Asset, TagCount } from "@/lib/types";

const { Dragger } = Upload;
const { Search, TextArea } = Input;

const SOURCE_OPTIONS = [
  { value: "", label: "全部来源" },
  { value: "upload", label: "上传" },
  { value: "archive", label: "任务归档" },
];

interface UploadForm {
  title?: string;
  description?: string;
  tags?: string[];
}

export default function LibraryPage() {
  const [form] = Form.useForm<UploadForm>();
  const [assets, setAssets] = useState<Asset[]>([]);
  const [total, setTotal] = useState(0);
  const [tags, setTags] = useState<TagCount[]>([]);
  const [query, setQuery] = useState("");
  const [tag, setTag] = useState("");
  const [sourceType, setSourceType] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, tagList] = await Promise.all([
        api.listAssets({
          q: query || undefined,
          tag: tag || undefined,
          sourceType: sourceType || undefined,
          limit: pageSize,
          offset: (page - 1) * pageSize,
        }),
        api.listTags(),
      ]);
      setAssets(list.items);
      setTotal(list.total);
      setTags(tagList);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setLoading(false);
    }
  }, [query, tag, sourceType, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const submitUpload = async () => {
    const file = fileList[0]?.originFileObj as File | undefined;
    if (!file) {
      setUploadError("请选择要上传的文件");
      return;
    }
    if (file.size === 0) {
      setUploadError("不能上传空文件");
      return;
    }
    try {
      const values = await form.validateFields();
      setSubmitting(true);
      setUploadError(null);
      setError(null);
      const created = await api.uploadAsset(file, {
        title: values.title,
        description: values.description,
        tags: values.tags,
      });
      setUploadOpen(false);
      setFileList([]);
      form.resetFields();
      setNotice(
        created.deduplicated
          ? `内容已存在，复用资料条目：${created.asset.title}`
          : `已上传：${created.asset.title}`,
      );
      setPage(1);
      await load();
    } catch (err) {
      if (err instanceof Error && err.name === "ValidationError") {
        return;
      }
      setUploadError(describeError(err));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space direction="vertical" size={0}>
          <Typography.Title level={4} style={{ marginBottom: 0 }}>
            资料库
          </Typography.Title>
          <Typography.Text type="secondary">
            文件与任务产物统一归档：sha256 内容寻址去重、标签与检索、在线预览。
          </Typography.Text>
        </Space>
        <Space>
          <Button
            icon={<UploadOutlined />}
            type="primary"
            onClick={() => {
              setUploadError(null);
              setUploadOpen(true);
            }}
          >
            上传资料
          </Button>
          <Button icon={<ReloadOutlined />} onClick={() => void load()} loading={loading}>
            刷新
          </Button>
        </Space>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}
      {notice ? (
        <Alert type="success" showIcon message={notice} closable onClose={() => setNotice(null)} />
      ) : null}

      <Card>
        <Space wrap size={12}>
          <Search
            placeholder="搜索标题、文件名、描述或标签"
            allowClear
            enterButton
            style={{ width: 320 }}
            onSearch={(value) => {
              setQuery(value.trim());
              setPage(1);
            }}
          />
          <Select
            value={tag}
            options={[
              { value: "", label: "全部标签" },
              ...tags.map((item) => ({ value: item.name, label: `${item.name} (${item.count})` })),
            ]}
            onChange={(value) => {
              setTag(value);
              setPage(1);
            }}
            style={{ width: 180 }}
          />
          <Select
            value={sourceType}
            options={SOURCE_OPTIONS}
            onChange={(value) => {
              setSourceType(value);
              setPage(1);
            }}
            style={{ width: 150 }}
          />
          {query || tag || sourceType ? (
            <Button
              onClick={() => {
                setQuery("");
                setTag("");
                setSourceType("");
                setPage(1);
              }}
            >
              清空筛选
            </Button>
          ) : null}
        </Space>
      </Card>

      <Card title={`资料列表（共 ${total} 条）`}>
        <Table<Asset>
          size="small"
          rowKey="id"
          loading={loading}
          dataSource={assets}
          pagination={{
            current: page,
            pageSize,
            total,
            showSizeChanger: false,
            showTotal: (count) => `共 ${count} 条`,
            onChange: (nextPage) => setPage(nextPage),
          }}
          locale={{ emptyText: <Empty description="还没有资料，先上传一个文件" /> }}
          columns={[
            {
              title: "标题",
              dataIndex: "title",
              render: (value: string, record) => (
                <Link href={`/library/${record.id}`}>{value}</Link>
              ),
            },
            {
              title: "标签",
              dataIndex: "tags",
              render: (value: string[]) =>
                value.length === 0 ? (
                  <Typography.Text type="secondary">-</Typography.Text>
                ) : (
                  <Space size={[4, 4]} wrap>
                    {value.map((name) => (
                      <Tag key={name} color="blue">
                        {name}
                      </Tag>
                    ))}
                  </Space>
                ),
            },
            {
              title: "来源",
              dataIndex: "source_type",
              width: 100,
              render: (value: string) => (
                <Tag color={value === "archive" ? "purple" : "default"}>
                  {value === "archive" ? "任务归档" : "上传"}
                </Tag>
              ),
            },
            {
              title: "大小",
              dataIndex: "size",
              width: 100,
              render: (value: number) => formatBytes(value),
            },
            {
              title: "创建时间",
              dataIndex: "created_at",
              width: 180,
              render: (value: string) => formatDateTime(value),
            },
            {
              title: "操作",
              width: 120,
              render: (_, record) => (
                <Space size={4}>
                  <Link href={`/library/${record.id}`}>
                    <Button type="link" size="small">
                      详情
                    </Button>
                  </Link>
                  <a href={record.download_url}>
                    <Button type="link" size="small">
                      下载
                    </Button>
                  </a>
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title="上传资料"
        open={uploadOpen}
        onCancel={() => {
          setUploadOpen(false);
          setUploadError(null);
        }}
        onOk={() => void submitUpload()}
        okText="上传"
        confirmLoading={submitting}
        destroyOnHidden
      >
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          {uploadError ? (
            <Alert
              type="error"
              showIcon
              message={uploadError}
              closable
              onClose={() => setUploadError(null)}
            />
          ) : null}
          <Dragger
            maxCount={1}
            fileList={fileList}
            beforeUpload={() => false}
            onChange={({ fileList: next }) => {
              setFileList(next.slice(-1));
              setUploadError(null);
            }}
          >
            <p className="ant-upload-drag-icon">
              <InboxOutlined />
            </p>
            <p className="ant-upload-text">点击或拖拽文件到此处</p>
            <Typography.Text type="secondary">相同内容只会保存一份（sha256 去重）</Typography.Text>
          </Dragger>
          <Form form={form} layout="vertical">
            <Form.Item name="title" label="标题">
              <Input placeholder="留空则使用文件名" maxLength={255} />
            </Form.Item>
            <Form.Item name="description" label="描述">
              <TextArea rows={2} maxLength={2000} />
            </Form.Item>
            <Form.Item name="tags" label="标签">
              <Select
                mode="tags"
                tokenSeparators={[",", "，"]}
                placeholder="输入后回车，可多选"
                options={tags.map((item) => ({ value: item.name, label: item.name }))}
              />
            </Form.Item>
          </Form>
        </Space>
      </Modal>
    </Space>
  );
}
