# A股强势候选概率榜系统 - 开发任务拆解（TASKS）

---

## 0. 总目标

构建一个每日自动运行的系统，输出 Top20 强势股票概率榜。

---

## 1. 数据层任务（Data Layer）

### T1.1 获取行情数据
- 拉取全市场日K数据
- 字段：
  - stock_code
  - open / high / low / close
  - volume
  - turnover_rate
- 输出表：ods_stock_price

---

### T1.2 获取资金数据
- 拉取主力净流入数据
- 字段：
  - stock_code
  - net_inflow
- 输出表：ods_stock_capital

---

### T1.3 获取板块数据
- 获取股票所属板块
- 获取板块涨幅、成交额
- 输出表：
  - ods_stock_sector
  - ods_sector_metrics

---

### T1.4 获取业绩数据（可选）
- 拉取净利润同比
- 输出表：ods_stock_fundamental

---

## 2. 数据处理层（DWD）

### T2.1 清洗行情数据
- 去重
- 按日期排序
- 补全缺失值
- 输出表：dwd_stock_price

---

### T2.2 清洗资金数据
- 对齐日期
- 缺失填0或剔除
- 输出表：dwd_stock_capital

---

### T2.3 关联板块数据
- 将股票与板块关联
- 输出表：dwd_stock_with_sector

---

## 3. 因子计算层（DWS）

---

### T3.1 计算资金因子
- 连续资金流入天数
- 近5日净流入累计
- 成交额变化

输出：
- capital_score（0~1）

---

### T3.2 计算板块因子
- 板块涨幅排名
- 板块成交额占比
- 涨停数量（可选）

输出：
- sector_score（0~1）

---

### T3.3 计算业绩因子（可选）
- 净利润同比
- 标准化处理

输出：
- fundamental_score

---

### T3.4 计算技术因子（简化版）
- 是否站上20日线
- 是否突破前高

输出：
- technical_score

---

## 4. 排名层（ADS）

---

### T4.1 计算综合评分
