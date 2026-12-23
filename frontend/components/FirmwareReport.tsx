"use client";

import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Row,
  Space,
  Spin,
  Statistic,
  Table,
  Tabs,
  Tag,
  Tree,
  Typography,
} from "antd";
import type { TreeDataNode } from "antd";
import { useEffect, useMemo, useState } from "react";

import { api, describeError } from "@/lib/api";
import {
  buildFirmwareTree,
  firmwareNodeSummary,
  firmwareTreeFileName,
  type FirmwareTreeItem,
} from "@/lib/firmware";
import { formatBytes } from "@/lib/format";
import type {
  FirmwareOmittedFile,
  FirmwarePartition,
  FirmwareReport,
  FirmwareWarning,
  JobDetail,
} from "@/lib/types";

function nodeTitle(node: FirmwareTreeItem): React.ReactNode {
  const name = firmwareTreeFileName(node.node.path);
  const summary = firmwareNodeSummary(node.node);
  return (
    <Space size={6} wrap>
      <Typography.Text strong={node.node.kind === "directory"}>{name}</Typography.Text>
      {node.node.kind === "partition" ? <Tag color="purple">分区</Tag> : null}
      {node.node.container ? <Tag>容器</Tag> : null}
      {summary ? <Typography.Text type="secondary">{summary}</Typography.Text> : null}
      {node.node.note ? (
        <Typography.Text type="secondary">（{node.node.note}）</Typography.Text>
      ) : null}
    </Space>
  );
}

function toTreeData(items: FirmwareTreeItem[]): TreeDataNode[] {
  return items.map((item) => ({
    key: item.key,
    title: nodeTitle(item),
    children: item.children.length > 0 ? toTreeData(item.children) : undefined,
  }));
}

function partitionColumns() {
  return [
    { title: "#", dataIndex: "index", width: 56 },
    { title: "方案", dataIndex: "scheme", width: 80 },
    {
      title: "偏移",
      dataIndex: "offset",
      width: 110,
      render: (value: number) => value.toLocaleString(),
    },
    {
      title: "大小",
      dataIndex: "size",
      width: 100,
      render: (value: number) => formatBytes(value),
    },
    { title: "类型", dataIndex: "type" },
    {
      title: "识别",
      dataIndex: "detected_format",
      width: 110,
      render: (value: string | null) => value ?? "-",
    },
    {
      title: "名称",
      dataIndex: "name",
      render: (value: string | null) => value ?? "-",
    },
  ];
}

function warningColumns() {
  return [
    { title: "代码", dataIndex: "code", width: 150 },
    { title: "说明", dataIndex: "message" },
    { title: "路径", dataIndex: "path", render: (value: string | null) => value ?? "-" },
  ];
}

function omittedColumns() {
  return [
    { title: "路径", dataIndex: "path" },
    {
      title: "大小",
      dataIndex: "size",
      width: 110,
      render: (value: number) => formatBytes(value),
    },
    { title: "原因", dataIndex: "reason", width: 150 },
  ];
}

export function FirmwareReportCard({ job }: { job: JobDetail }) {
  const reportArtifact = job.artifacts.find((artifact) => artifact.name === "report.json");
  const packageArtifact = job.artifacts.find(
    (artifact) => artifact.name === "extracted.zip",
  );
  const summaryArtifact = job.artifacts.find(
    (artifact) => artifact.name === "summary.txt",
  );
  const reportUrl = reportArtifact?.download_url;
  const [report, setReport] = useState<FirmwareReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!reportUrl) {
      setReport(null);
      return;
    }
    let alive = true;
    setLoading(true);
    setError(null);
    api
      .artifactJson<FirmwareReport>(reportUrl)
      .then((data) => {
        if (alive) {
          setReport(data);
        }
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
  }, [reportUrl]);

  const treeData = useMemo(
    () => toTreeData(buildFirmwareTree(report?.tree ?? [])),
    [report],
  );

  if (!reportArtifact) {
    return null;
  }

  const downloads = (
    <Space wrap>
      <a href={reportArtifact.download_url}>
        <Button size="small">report.json</Button>
      </a>
      {packageArtifact ? (
        <a href={packageArtifact.download_url}>
          <Button size="small" type="primary">
            extracted.zip
          </Button>
        </a>
      ) : null}
      {summaryArtifact ? (
        <a href={summaryArtifact.download_url}>
          <Button size="small">summary.txt</Button>
        </a>
      ) : null}
    </Space>
  );

  return (
    <Card title="固件提取报告" extra={downloads}>
      {loading && !report ? (
        <div style={{ padding: 24, textAlign: "center" }}>
          <Spin />
        </div>
      ) : null}
      {error ? (
        <Alert type="error" showIcon message={`报告读取失败：${error}`} />
      ) : null}
      {report ? (
        <Space direction="vertical" size={16} style={{ width: "100%" }}>
          {report.status !== "succeeded" ? (
            <Alert
              type="warning"
              showIcon
              message={`提取部分完成（${report.status}）`}
              description={`共 ${report.warnings.length} 条警告、${report.omitted.length} 个文件未打入提取包；详情见下方页签。`}
            />
          ) : null}

          <Tabs
            items={[
              {
                key: "overview",
                label: "概览",
                children: (
                  <Space direction="vertical" size={16} style={{ width: "100%" }}>
                    <Row gutter={16}>
                      <Col xs={12} md={6}>
                        <Statistic title="提取文件" value={report.stats.files} />
                      </Col>
                      <Col xs={12} md={6}>
                        <Statistic
                          title="解压总量"
                          value={formatBytes(report.stats.extracted_bytes)}
                        />
                      </Col>
                      <Col xs={12} md={6}>
                        <Statistic title="分区" value={report.stats.partitions} />
                      </Col>
                      <Col xs={12} md={6}>
                        <Statistic
                          title="警告"
                          value={report.stats.warnings}
                          valueStyle={
                            report.stats.warnings > 0 ? { color: "#faad14" } : undefined
                          }
                        />
                      </Col>
                    </Row>
                    <Descriptions column={2} size="small" bordered>
                      <Descriptions.Item label="状态" span={2}>
                        <Tag color={report.status === "succeeded" ? "green" : "orange"}>
                          {report.status}
                        </Tag>
                        <Typography.Text type="secondary">
                          耗时 {report.duration_ms} ms
                        </Typography.Text>
                      </Descriptions.Item>
                      <Descriptions.Item label="输入">
                        {report.input.filename} · {formatBytes(report.input.size)}
                      </Descriptions.Item>
                      <Descriptions.Item label="识别">
                        {report.input.format} · {report.input.description}
                      </Descriptions.Item>
                      <Descriptions.Item label="sha256" span={2}>
                        <Typography.Text code copyable>
                          {report.input.sha256}
                        </Typography.Text>
                      </Descriptions.Item>
                      <Descriptions.Item label="解包预算">
                        深度 {report.limits.depth} · 文件 {report.limits.max_files} · 总量{" "}
                        {formatBytes(report.limits.max_bytes)} · 包{" "}
                        {formatBytes(report.limits.package_bytes)}
                      </Descriptions.Item>
                      <Descriptions.Item label="提取包">
                        {report.stats.packaged_files} 个文件 ·{" "}
                        {formatBytes(report.stats.packaged_bytes)}
                      </Descriptions.Item>
                      <Descriptions.Item label="引擎" span={2}>
                        {report.engine.name} {report.runner_version} · 外部工具：
                        {Object.entries(report.engine.external_tools)
                          .filter(([, available]) => available)
                          .map(([name]) => name)
                          .join(", ") || "无"}
                      </Descriptions.Item>
                    </Descriptions>
                  </Space>
                ),
              },
              {
                key: "tree",
                label: `文件树（${report.tree.length}）`,
                children:
                  treeData.length > 0 ? (
                    <Tree
                      showLine
                      height={420}
                      treeData={treeData}
                      defaultExpandedKeys={treeData.slice(0, 3).map((item) => item.key)}
                    />
                  ) : (
                    <Empty description="没有可展示的文件树" />
                  ),
              },
              {
                key: "partitions",
                label: `分区（${report.partitions.length}）`,
                children:
                  report.partitions.length > 0 ? (
                    <Table<FirmwarePartition>
                      size="small"
                      rowKey="index"
                      pagination={false}
                      dataSource={report.partitions}
                      columns={partitionColumns()}
                    />
                  ) : (
                    <Empty description="未识别到分区表" />
                  ),
              },
              {
                key: "warnings",
                label: `警告（${report.warnings.length}）`,
                children: (
                  <Space direction="vertical" size={16} style={{ width: "100%" }}>
                    {report.warnings.length > 0 ? (
                      <Table<FirmwareWarning>
                        size="small"
                        rowKey={(row) => `${row.code}-${row.path ?? ""}-${row.message}`}
                        pagination={false}
                        dataSource={report.warnings}
                        columns={warningColumns()}
                      />
                    ) : (
                      <Empty description="没有警告" />
                    )}
                    {report.omitted.length > 0 ? (
                      <div>
                        <Typography.Title level={5}>未打入提取包</Typography.Title>
                        <Table<FirmwareOmittedFile>
                          size="small"
                          rowKey="path"
                          pagination={false}
                          dataSource={report.omitted}
                          columns={omittedColumns()}
                        />
                      </div>
                    ) : null}
                  </Space>
                ),
              },
              {
                key: "raw",
                label: "原始报告",
                children: (
                  <pre
                    style={{
                      maxHeight: 480,
                      overflow: "auto",
                      margin: 0,
                      padding: 12,
                      background: "#fafafa",
                      borderRadius: 6,
                      fontSize: 12,
                    }}
                  >
                    {JSON.stringify(report, null, 2)}
                  </pre>
                ),
              },
            ]}
          />
        </Space>
      ) : null}
    </Card>
  );
}
