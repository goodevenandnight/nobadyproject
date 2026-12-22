"use client";

import { ArrowLeftOutlined, DownloadOutlined } from "@ant-design/icons";
import {
  Alert,
  Button,
  Card,
  Descriptions,
  List,
  Select,
  Space,
  Spin,
  Tag,
  Typography,
} from "antd";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { api, describeError } from "@/lib/api";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { AssetDetail, AssetReferences, TagCount } from "@/lib/types";

function isTextLike(mime: string): boolean {
  return mime.startsWith("text/") || mime === "application/json" || mime.endsWith("+json");
}

export default function LibraryDetailPage() {
  const params = useParams<{ id: string }>();
  const assetId = params.id;
  const [asset, setAsset] = useState<AssetDetail | null>(null);
  const [references, setReferences] = useState<AssetReferences | null>(null);
  const [tags, setTags] = useState<TagCount[]>([]);
  const [selectedTags, setSelectedTags] = useState<string[]>([]);
  const [textPreview, setTextPreview] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const [detail, tagList, refs] = await Promise.all([
        api.getAsset(assetId),
        api.listTags(),
        api.assetReferences(assetId),
      ]);
      setAsset(detail);
      setSelectedTags(detail.tags);
      setTags(tagList);
      setReferences(refs);
      setError(null);
    } catch (err) {
      setError(describeError(err));
    }
  }, [assetId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!asset?.preview_url || !isTextLike(asset.mime)) {
      setTextPreview(null);
      return;
    }
    let alive = true;
    fetch(asset.preview_url, { credentials: "include" })
      .then(async (response) => {
        if (!response.ok) {
          throw new Error(`预览失败（HTTP ${response.status}）`);
        }
        return response.text();
      })
      .then((text) => {
        if (alive) {
          setTextPreview(text.slice(0, 20000));
        }
      })
      .catch((err: Error) => {
        if (alive) {
          setError(err.message);
        }
      });
    return () => {
      alive = false;
    };
  }, [asset]);

  const saveTags = async () => {
    if (!asset) {
      return;
    }
    setSaving(true);
    try {
      const updated = await api.updateAssetTags(asset.id, selectedTags);
      setAsset({ ...asset, tags: updated.tags });
      setNotice("标签已保存");
      await load();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setSaving(false);
    }
  };

  if (!asset) {
    return (
      <div style={{ padding: 48, textAlign: "center" }}>
        {error ? <Alert type="error" showIcon message={error} /> : <Spin />}
      </div>
    );
  }

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space style={{ width: "100%", justifyContent: "space-between" }} wrap>
        <Space>
          <Link href="/library">
            <Button icon={<ArrowLeftOutlined />}>资料库</Button>
          </Link>
          <Typography.Title level={4} style={{ margin: 0 }}>
            {asset.title}
          </Typography.Title>
          <Tag color={asset.source_type === "archive" ? "purple" : "default"}>
            {asset.source_type === "archive" ? "任务归档" : "上传"}
          </Tag>
        </Space>
        <a href={asset.download_url}>
          <Button type="primary" icon={<DownloadOutlined />}>
            下载
          </Button>
        </a>
      </Space>

      {error ? (
        <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />
      ) : null}
      {notice ? (
        <Alert type="success" showIcon message={notice} closable onClose={() => setNotice(null)} />
      ) : null}

      <Card title="基本信息">
        <Descriptions column={2} size="small">
          <Descriptions.Item label="文件名">{asset.filename}</Descriptions.Item>
          <Descriptions.Item label="大小">{formatBytes(asset.size)}</Descriptions.Item>
          <Descriptions.Item label="类型">{asset.mime}</Descriptions.Item>
          <Descriptions.Item label="创建时间">{formatDateTime(asset.created_at)}</Descriptions.Item>
          <Descriptions.Item label="sha256" span={2}>
            <Typography.Text code copyable>
              {asset.sha256 ?? "-"}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="描述" span={2}>
            {asset.description || "-"}
          </Descriptions.Item>
          {asset.source_job_id ? (
            <Descriptions.Item label="来源任务" span={2}>
              <Link href={`/jobs/${asset.source_job_id}`}>{asset.source_job_id}</Link>
            </Descriptions.Item>
          ) : null}
        </Descriptions>
      </Card>

      <Card title="标签">
        <Space direction="vertical" size={12} style={{ width: "100%" }}>
          <Space size={[4, 4]} wrap>
            {asset.tags.length === 0 ? (
              <Typography.Text type="secondary">暂无标签</Typography.Text>
            ) : (
              asset.tags.map((name) => (
                <Tag key={name} color="blue">
                  {name}
                </Tag>
              ))
            )}
          </Space>
          <Space>
            <Select
              mode="tags"
              value={selectedTags}
              onChange={(value) => setSelectedTags(value)}
              tokenSeparators={[",", "，"]}
              options={tags.map((item) => ({ value: item.name, label: item.name }))}
              style={{ minWidth: 320 }}
              placeholder="输入标签后回车"
            />
            <Button type="primary" loading={saving} onClick={() => void saveTags()}>
              保存标签
            </Button>
          </Space>
        </Space>
      </Card>

      <Card title="被引用" size="small">
        {references && references.notes.length === 0 && references.work_links.length === 0 ? (
          <Typography.Text type="secondary">还没有笔记或工作项引用该资料</Typography.Text>
        ) : (
          <Space direction="vertical" size={12} style={{ width: "100%" }}>
            {references && references.notes.length > 0 ? (
              <Space direction="vertical" size={4} style={{ width: "100%" }}>
                <Typography.Text strong>知识库笔记</Typography.Text>
                <List
                  size="small"
                  dataSource={references.notes}
                  renderItem={(item) => (
                    <List.Item>
                      <Link href={`/knowledge/${item.id}`}>{item.title}</Link>
                    </List.Item>
                  )}
                />
              </Space>
            ) : null}
            {references && references.work_links.length > 0 ? (
              <Space direction="vertical" size={4} style={{ width: "100%" }}>
                <Typography.Text strong>工作中心引用</Typography.Text>
                <List
                  size="small"
                  dataSource={references.work_links}
                  renderItem={(item) => (
                    <List.Item>
                      <Space size={8}>
                        {item.project_id ? (
                          <Link href={`/work/projects/${item.project_id}`}>
                            {item.project_name ?? "项目"}
                          </Link>
                        ) : (
                          <Typography.Text>项目</Typography.Text>
                        )}
                        {item.item_title ? <Tag color="blue">{item.item_title}</Tag> : <Tag>项目级</Tag>}
                        <Typography.Text type="secondary">{item.note || ""}</Typography.Text>
                      </Space>
                    </List.Item>
                  )}
                />
              </Space>
            ) : null}
          </Space>
        )}
      </Card>

      <Card title="预览">
        {!asset.preview_url ? (
          <Typography.Text type="secondary">该文件类型不支持在线预览，请下载查看。</Typography.Text>
        ) : asset.mime.startsWith("image/") ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={asset.preview_url}
            alt={asset.title}
            style={{ maxWidth: "100%", maxHeight: 640, display: "block" }}
          />
        ) : asset.mime === "application/pdf" ? (
          <iframe
            src={asset.preview_url}
            title={asset.title}
            style={{ width: "100%", height: 640, border: "1px solid #f0f0f0" }}
          />
        ) : textPreview !== null ? (
          <pre
            style={{
              maxHeight: 640,
              overflow: "auto",
              background: "#fafafa",
              padding: 12,
              margin: 0,
              whiteSpace: "pre-wrap",
            }}
          >
            {textPreview}
          </pre>
        ) : (
          <Spin />
        )}
      </Card>
    </Space>
  );
}
