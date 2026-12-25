-- Initial schema for an empty MySQL database.

CREATE TABLE IF NOT EXISTS `electricity_data` (
  `id` int NOT NULL AUTO_INCREMENT,
  `datetime` datetime NOT NULL,
  `price` decimal(8,4) DEFAULT NULL,
  `is_holiday` tinyint DEFAULT '0',
  `wind_power` decimal(10,2) DEFAULT NULL,
  `solar_power` decimal(10,2) DEFAULT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `province` varchar(20) DEFAULT NULL,
  `load_mw` decimal(12,3) DEFAULT NULL,
  `tie_line_mw` decimal(10,3) DEFAULT NULL,
  `day_ahead_price` decimal(8,4) DEFAULT NULL,
  `declared_load` decimal(12,5) DEFAULT NULL,
  `commercial_consumption` decimal(12,5) DEFAULT NULL,
  `factory_consumption` decimal(12,5) DEFAULT NULL,
  `electricity_consumption` decimal(12,5) DEFAULT NULL,
  `maintenance_capacity_mw` decimal(12,3) DEFAULT NULL,
  `maintenance_count` int DEFAULT NULL,
  `is_pre_holiday` int DEFAULT '0' COMMENT '节前过渡日: 1=是',
  `is_post_holiday` int DEFAULT '0' COMMENT '节后过渡日: 1=是',
  `holiday_name` varchar(20) DEFAULT NULL COMMENT '节假日名称',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_province_datetime` (`province`, `datetime`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `energy_prices` (
  `id` int NOT NULL AUTO_INCREMENT,
  `datetime` datetime NOT NULL,
  `gas_price_hh` decimal(10,4) DEFAULT NULL COMMENT 'Henry Hub天然气 USD/MMBtu',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `carbon_price_cea` decimal(10,2) DEFAULT NULL COMMENT '全国CEA碳价 元/吨',
  `carbon_price_gdea` decimal(10,2) DEFAULT NULL COMMENT '广东GDEA碳价 元/吨',
  `gas_price_jkm` decimal(10,4) DEFAULT NULL COMMENT 'JKM亚洲LNG USD/MMBtu',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_dt` (`datetime`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `prediction_log` (
  `id` int NOT NULL AUTO_INCREMENT,
  `predict_datetime` datetime NOT NULL,
  `province` varchar(20) DEFAULT NULL,
  `input_data` json DEFAULT NULL,
  `predicted_load` decimal(12,3) DEFAULT NULL,
  `predicted_price` decimal(8,4) DEFAULT NULL,
  `actual_price` decimal(8,4) DEFAULT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `weather_data` (
  `id` int NOT NULL AUTO_INCREMENT,
  `datetime` datetime NOT NULL,
  `temperature` decimal(5,2) DEFAULT NULL,
  `humidity` decimal(5,2) DEFAULT NULL,
  `wind_speed` decimal(5,2) DEFAULT NULL,
  `solar_rad` decimal(8,2) DEFAULT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `city` varchar(50) DEFAULT NULL,
  `apparent_temp` decimal(5,2) DEFAULT NULL,
  `dni` decimal(8,2) DEFAULT NULL,
  `wind_direction` decimal(5,1) DEFAULT NULL,
  `precipitation` decimal(6,2) DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_city_datetime` (`city`, `datetime`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
