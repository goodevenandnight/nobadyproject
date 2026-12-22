"use client";

import { Alert, Card, List, Space, Tag, Typography } from "antd";

interface ModulePlaceholderProps {
  title: string;
  phase: string;
  summary: string;
  planned: string[];
}

export function ModulePlaceholder({ title, phase, summary, planned }: ModulePlaceholderProps) {
  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Card>
        <Space direction="vertical" size={8} style={{ width: "100%" }}>
          <Space size="middle">
            <Typography.Title level={4} style={{ margin: 0 }}>
              {title}
            </Typography.Title>
            <Tag color="blue">{phase}</Tag>
            <Tag>占位页</Tag>
          </Space>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
            {summary}
          </Typography.Paragraph>
        </Space>
      </Card>

      <Alert
        type="info"
        showIcon
        message="该模块尚未进入当前交付阶段"
        description="当前只保留导航与占位入口，避免出现半成品交互；按架构分期计划实现后再开放数据操作。"
      />

      <Card title="计划范围">
        <List
          dataSource={planned}
          renderItem={(item) => (
            <List.Item>
              <Typography.Text>{item}</Typography.Text>
            </List.Item>
          )}
        />
      </Card>
    </Space>
  );
}
