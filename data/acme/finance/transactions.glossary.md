# Orders: column meanings

- order_id: unique order number.
- order_date: the day the customer order was booked.
- quarter: fiscal quarter of the order, written like 2024Q3. Fiscal quarters equal calendar quarters.
- region: sales region: APAC (Asia Pacific), EMEA (Europe, Middle East, Africa) or Americas.
- product: product line: Sensors, Controllers or Services.
- channel: how the customer bought: Direct, Distributor or Online.
- order_value_usd: order value in whole US dollars (not thousands). Revenue in the finance workbooks is in USD thousand,
  so revenue_usd_k x 1000 equals the sum of order_value_usd for the same quarter, region and product.
