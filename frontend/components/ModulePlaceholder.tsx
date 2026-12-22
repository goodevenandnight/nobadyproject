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
        message="P0 阶段只保证导航与鉴权可用"
        description="该模块的业务页面按架构分期计划实现，当前不提供数据操作入口，避免出现半成品交互。"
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
