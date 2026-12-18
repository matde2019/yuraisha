-- phpMyAdmin SQL Dump
-- version 5.2.1
-- https://www.phpmyadmin.net/
--
-- Host: 127.0.0.1
-- Generation Time: Dec 18, 2026 at 08:26 AM
-- Server version: 10.4.32-MariaDB
-- PHP Version: 8.2.12

SET SQL_MODE = "NO_AUTO_VALUE_ON_ZERO";
START TRANSACTION;
SET time_zone = "+00:00";


/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!40101 SET NAMES utf8mb4 */;

--
-- Database: `yuraisha_inventory`
--

-- --------------------------------------------------------

--
-- Table structure for table `tbl_client`
--

CREATE TABLE `tbl_client` (
  `client_id` int(11) NOT NULL,
  `client_name` varchar(100) NOT NULL,
  `credit_limit` decimal(12,2) NOT NULL DEFAULT 0.00,
  `warning_threshold_pct` tinyint(4) NOT NULL DEFAULT 80,
  `deal_box_per_month` int(11) NOT NULL DEFAULT 0,
  `delayed_payment_count` int(11) NOT NULL DEFAULT 0,
  `strike_baseline` int(11) NOT NULL DEFAULT 0,
  `status` varchar(20) NOT NULL DEFAULT 'active',
  `cutoff_at` datetime DEFAULT NULL,
  `reactivated_by` int(11) DEFAULT NULL,
  `reactivated_at` datetime DEFAULT NULL,
  `created_at` datetime DEFAULT current_timestamp(),
  `updated_at` datetime DEFAULT current_timestamp() ON UPDATE current_timestamp()
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_client`
--

INSERT INTO `tbl_client` (`client_id`, `client_name`, `credit_limit`, `warning_threshold_pct`, `deal_box_per_month`, `delayed_payment_count`, `strike_baseline`, `status`, `cutoff_at`, `reactivated_by`, `reactivated_at`, `created_at`, `updated_at`) VALUES
(7, 'Zahid', 0.00, 80, 500, 0, 0, 'active', NULL, NULL, NULL, '2026-12-11 19:02:47', '2026-12-11 19:02:47'),
(8, 'lokman', 0.00, 80, 100, 0, 0, 'active', NULL, NULL, NULL, '2026-12-16 19:39:44', '2026-12-16 19:39:44'),
(9, 'john doe', 0.00, 80, 100, 0, 0, 'active', NULL, NULL, NULL, '2026-12-17 00:21:57', '2026-12-17 00:21:57'),
(10, 'danielf', 0.00, 80, 100, 3, 0, 'cutoff', NULL, NULL, NULL, '2026-12-17 00:32:03', '2026-12-17 01:00:00'),
(11, 'asd', 0.00, 80, 50, 3, 0, 'cutoff', NULL, NULL, NULL, '2026-12-17 14:45:28', '2026-12-18 03:28:22');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_client_contact`
--

CREATE TABLE `tbl_client_contact` (
  `contact_id` int(11) NOT NULL,
  `client_id` int(11) NOT NULL,
  `contact_type` varchar(10) NOT NULL,
  `contact_label` varchar(50) DEFAULT NULL,
  `contact_value` varchar(120) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_client_contact`
--

INSERT INTO `tbl_client_contact` (`contact_id`, `client_id`, `contact_type`, `contact_label`, `contact_value`) VALUES
(28, 8, 'phone', 'owner', '123'),
(29, 8, 'email', 'owner', 'lokman03@gmail.com'),
(30, 9, 'phone', 'owner', '011-1231234'),
(31, 9, 'phone', 'wingman', '011-1231235'),
(32, 9, 'email', 'owner', 'jd@gmail.com'),
(33, 10, 'phone', 'owner', '011-1231234'),
(34, 11, 'phone', '', '1213'),
(35, 11, 'phone', '', '121212'),
(36, 11, 'email', 'tgaizat03@gmail.com', 'tgaizat03@gmail.com');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_client_delay_log`
--

CREATE TABLE `tbl_client_delay_log` (
  `transaction_id` int(11) NOT NULL,
  `client_id` int(11) NOT NULL,
  `recorded_at` timestamp NOT NULL DEFAULT current_timestamp()
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_client_delay_log`
--

INSERT INTO `tbl_client_delay_log` (`transaction_id`, `client_id`, `recorded_at`) VALUES
(45, 10, '2026-12-16 17:00:00'),
(46, 10, '2026-12-16 16:59:52'),
(47, 10, '2026-12-16 16:59:26'),
(63, 11, '2026-12-17 19:23:40'),
(64, 11, '2026-12-17 19:24:15'),
(66, 11, '2026-12-17 19:28:22');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_client_transaction`
--

CREATE TABLE `tbl_client_transaction` (
  `transaction_id` int(11) NOT NULL,
  `user_id` int(11) DEFAULT NULL,
  `transaction_type` varchar(20) NOT NULL DEFAULT 'sale',
  `client_name` varchar(100) NOT NULL,
  `item_description` varchar(100) DEFAULT NULL,
  `quantity_sold` int(11) NOT NULL,
  `quantity_value` decimal(10,2) DEFAULT NULL,
  `quantity_unit` varchar(30) DEFAULT NULL,
  `unit_cost` decimal(10,2) DEFAULT NULL,
  `oil_used_kg` decimal(10,2) NOT NULL DEFAULT 0.00,
  `plastic_used_units` int(11) NOT NULL DEFAULT 0,
  `transaction_amount` decimal(10,2) NOT NULL DEFAULT 0.00,
  `transaction_status` varchar(20) DEFAULT NULL,
  `transaction_date` date NOT NULL,
  `due_date` date DEFAULT NULL,
  `tracking_number` varchar(50) DEFAULT NULL,
  `delivery_expected_at` datetime DEFAULT NULL,
  `delivery_actual_at` datetime DEFAULT NULL,
  `shipping_status` varchar(20) DEFAULT NULL,
  `hide_from_tracking` tinyint(1) NOT NULL DEFAULT 0,
  `delay_recorded` tinyint(1) NOT NULL DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_client_transaction`
--

INSERT INTO `tbl_client_transaction` (`transaction_id`, `user_id`, `transaction_type`, `client_name`, `item_description`, `quantity_sold`, `quantity_value`, `quantity_unit`, `unit_cost`, `oil_used_kg`, `plastic_used_units`, `transaction_amount`, `transaction_status`, `transaction_date`, `due_date`, `tracking_number`, `delivery_expected_at`, `delivery_actual_at`, `shipping_status`, `hide_from_tracking`, `delay_recorded`) VALUES
(57, 1, 'sale', 'Zahid', 'Finished Oil Boxes', 1, 1.00, 'boxes', NULL, 17.00, 17, 42.50, 'completed', '2026-12-16', '2026-12-17', 'OD001', '2026-12-16 00:00:00', '2026-12-17 03:03:54', 'received', 1, 0),
(58, 1, 'sale', 'lokman', 'Finished Oil Boxes', 1, 1.00, 'boxes', NULL, 17.00, 17, 42.50, 'completed', '2026-12-16', '2026-12-17', 'OD002', '2026-12-16 00:00:00', '2026-12-17 03:04:13', 'received', 1, 0),
(59, 1, 'purchase', 'Mr Han (Box)', 'Box', 0, 1.00, 'pieces', 1.00, 0.00, 0, 1.00, 'completed', '2026-12-16', NULL, 'ID001', NULL, NULL, 'pending', 1, 0),
(60, 1, 'purchase', 'Mr Han (Box)', 'Box', 0, 50.00, 'pieces', 1.00, 0.00, 0, 50.00, 'completed', '2026-12-16', NULL, 'ID002', '2026-12-16 00:00:00', '2026-12-17 03:04:50', 'received', 1, 0),
(61, 1, 'sale', 'john doe', 'Finished Oil Boxes', 10, 10.00, 'boxes', NULL, 170.00, 170, 425.00, 'pending', '2026-12-17', '2026-12-18', 'OD003', '2026-12-17 00:00:00', '2026-12-17 14:42:31', 'received', 0, 0),
(62, 1, 'purchase', 'Mr Han (Box)', 'Box', 0, 50.00, 'packs', 1.00, 0.00, 0, 50.00, 'pending', '2026-12-17', NULL, 'ID003', '2026-12-17 00:00:00', '2026-12-17 14:43:19', 'received', 0, 0),
(63, 1, 'sale', 'asd', 'Finished Oil Boxes', 20, 20.00, 'boxes', NULL, 340.00, 340, 850.00, 'pending', '2026-12-17', '2026-12-17', 'OD004', '2026-12-17 00:00:00', '2026-12-18 03:22:42', 'received', 0, 0),
(64, 1, 'sale', 'asd', 'Finished Oil Boxes', 20, 20.00, 'boxes', NULL, 340.00, 340, 850.00, 'pending', '2026-12-17', '2026-12-17', 'OD005', '2026-12-17 00:00:00', '2026-12-18 03:24:25', 'received', 0, 0),
(65, 1, 'sale', 'asd', 'Finished Oil Boxes', 5, 5.00, 'boxes', NULL, 85.00, 85, 212.50, 'pending', '2026-12-17', '2026-12-18', 'OD006', '2026-12-17 00:00:00', '2026-12-18 03:26:53', 'received', 0, 0);

-- --------------------------------------------------------

--
-- Table structure for table `tbl_company_payment_info`
--

CREATE TABLE `tbl_company_payment_info` (
  `id` int(11) NOT NULL DEFAULT 1,
  `bank_name` varchar(100) NOT NULL DEFAULT '',
  `account_name` varchar(150) NOT NULL DEFAULT '',
  `account_number` varchar(60) NOT NULL DEFAULT '',
  `qr_image_path` varchar(255) NOT NULL DEFAULT '',
  `updated_by` int(11) DEFAULT NULL,
  `updated_at` timestamp NOT NULL DEFAULT current_timestamp() ON UPDATE current_timestamp()
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_company_payment_info`
--

INSERT INTO `tbl_company_payment_info` (`id`, `bank_name`, `account_name`, `account_number`, `qr_image_path`, `updated_by`, `updated_at`) VALUES
(1, 'Bank islam', 'Yuraisha Bright Sdn. Bhd.', '121212121212', 'uploads/payment/4d3d87dd66eb_TgAizat_BIMB.jpg', 1, '2026-12-17 06:46:06');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_delivery_log`
--

CREATE TABLE `tbl_delivery_log` (
  `delivery_id` int(11) NOT NULL,
  `supplier_id` int(11) DEFAULT NULL,
  `material_id` int(11) DEFAULT NULL,
  `user_id` int(11) DEFAULT NULL,
  `tracking_number` varchar(50) DEFAULT NULL,
  `quantity_delivered` int(11) NOT NULL,
  `expected_arrival` datetime DEFAULT NULL,
  `actual_arrival` datetime DEFAULT NULL,
  `shipping_status` varchar(20) DEFAULT NULL,
  `movement_type` varchar(20) NOT NULL DEFAULT 'inbound',
  `client_name` varchar(100) DEFAULT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- --------------------------------------------------------

--
-- Table structure for table `tbl_material`
--

CREATE TABLE `tbl_material` (
  `material_id` int(11) NOT NULL,
  `material_name` varchar(50) NOT NULL,
  `current_quantity` decimal(10,2) NOT NULL DEFAULT 0.00,
  `low_stock_threshold` decimal(10,0) NOT NULL DEFAULT 0,
  `last_updated` datetime DEFAULT current_timestamp() ON UPDATE current_timestamp()
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_material`
--

INSERT INTO `tbl_material` (`material_id`, `material_name`, `current_quantity`, `low_stock_threshold`, `last_updated`) VALUES
(1, 'Cooking Oil (Kg)', 27464.00, 17000, '2026-12-18 03:26:53'),
(2, 'Empty Boxes', 10043.00, 3000, '2026-12-18 03:26:53'),
(3, 'Plastic Packs', 99065.00, 50000, '2026-12-18 03:26:53');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_payment_receipt`
--

CREATE TABLE `tbl_payment_receipt` (
  `receipt_id` int(11) NOT NULL,
  `transaction_id` int(11) NOT NULL,
  `payment_date` date NOT NULL,
  `reference_number` varchar(100) NOT NULL DEFAULT '',
  `amount_paid` decimal(12,2) NOT NULL DEFAULT 0.00,
  `payment_method` varchar(50) NOT NULL DEFAULT 'Online Transfer',
  `receipt_file_path` varchar(255) NOT NULL DEFAULT '',
  `receipt_file_name` varchar(255) NOT NULL DEFAULT '',
  `is_verified` tinyint(1) NOT NULL DEFAULT 0,
  `uploaded_by` int(11) DEFAULT NULL,
  `created_at` timestamp NOT NULL DEFAULT current_timestamp()
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_payment_receipt`
--

INSERT INTO `tbl_payment_receipt` (`receipt_id`, `transaction_id`, `payment_date`, `reference_number`, `amount_paid`, `payment_method`, `receipt_file_path`, `receipt_file_name`, `is_verified`, `uploaded_by`, `created_at`) VALUES
(3, 41, '2026-12-17', '2026', 2125.00, 'Online Transfer', 'uploads/receipts/201d45c75f27_s5.jpg', 's5.jpg', 1, 1, '2026-12-16 16:57:36');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_subsidy_tracker`
--

CREATE TABLE `tbl_subsidy_tracker` (
  `subsidy_id` int(11) NOT NULL,
  `subsidy_year` int(11) NOT NULL,
  `subsidy_month` tinyint(4) NOT NULL,
  `status` varchar(10) NOT NULL DEFAULT 'unpaid',
  `updated_by` int(11) DEFAULT NULL,
  `updated_at` datetime DEFAULT current_timestamp() ON UPDATE current_timestamp()
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_subsidy_tracker`
--

INSERT INTO `tbl_subsidy_tracker` (`subsidy_id`, `subsidy_year`, `subsidy_month`, `status`, `updated_by`, `updated_at`) VALUES
(1, 2026, 1, 'paid', 1, '2026-12-12 00:49:36'),
(2, 2025, 1, 'paid', 1, '2026-11-27 15:11:22'),
(3, 2025, 2, 'paid', 1, '2026-11-27 15:11:26'),
(4, 2025, 3, 'paid', 1, '2026-11-27 15:11:29'),
(5, 2025, 4, 'paid', 1, '2026-11-27 15:11:31'),
(6, 2025, 5, 'paid', 1, '2026-11-27 15:11:33'),
(7, 2025, 6, 'paid', 1, '2026-11-27 15:11:35'),
(8, 2025, 7, 'paid', 1, '2026-11-27 15:11:36'),
(9, 2025, 8, 'paid', 1, '2026-11-27 15:11:37'),
(10, 2025, 9, 'paid', 1, '2026-11-27 15:11:38'),
(11, 2025, 10, 'paid', 1, '2026-11-27 15:11:40'),
(12, 2025, 11, 'paid', 1, '2026-11-27 15:11:42'),
(13, 2025, 12, 'paid', 1, '2026-11-27 15:11:43'),
(14, 2026, 2, 'paid', 1, '2026-12-05 15:07:27'),
(15, 2026, 3, 'paid', 1, '2026-12-05 15:07:29'),
(16, 2026, 4, 'paid', 1, '2026-11-27 15:11:57'),
(17, 2026, 5, 'paid', 1, '2026-11-27 15:11:59'),
(18, 2026, 6, 'paid', 1, '2026-11-27 15:12:02'),
(21, 2026, 8, 'paid', 1, '2026-12-02 12:51:03'),
(22, 2026, 7, 'paid', 1, '2026-12-02 02:18:17'),
(25, 2026, 9, 'paid', 1, '2026-12-02 12:51:05'),
(26, 2026, 10, 'paid', 1, '2026-12-17 01:08:54'),
(27, 2026, 11, 'paid', 1, '2026-12-17 01:08:56');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_supplier`
--

CREATE TABLE `tbl_supplier` (
  `supplier_id` int(11) NOT NULL,
  `supplier_name` varchar(100) NOT NULL,
  `contact_phone` varchar(50) DEFAULT NULL,
  `contact_email` varchar(150) DEFAULT NULL,
  `contact_number` varchar(20) DEFAULT NULL,
  `email` varchar(100) DEFAULT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_supplier`
--

INSERT INTO `tbl_supplier` (`supplier_id`, `supplier_name`, `contact_phone`, `contact_email`, `contact_number`, `email`) VALUES
(1, 'FGV (Oil)', NULL, NULL, '123-456-7890', 'contact@apexlogistics.com'),
(2, 'Box supplier', NULL, NULL, '098-765-4321', 'sales@brightsupply.com'),
(3, 'plastic supplier', NULL, NULL, '555-123-4567', 'info@metropackaging.com');

-- --------------------------------------------------------

--
-- Table structure for table `tbl_user`
--

CREATE TABLE `tbl_user` (
  `user_id` int(11) NOT NULL,
  `username` varchar(50) NOT NULL,
  `password` varchar(255) NOT NULL,
  `employee_name` varchar(100) NOT NULL,
  `email` varchar(100) NOT NULL,
  `user_role` varchar(20) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

--
-- Dumping data for table `tbl_user`
--

INSERT INTO `tbl_user` (`user_id`, `username`, `password`, `employee_name`, `email`, `user_role`) VALUES
(1, 'admin', 'scrypt:32768:8:1$pfA6itEPqtgwiXzm$a19b24dd1f62a3854f7a8ad11e7c7cb8ea7deabc8c4e82a0d8510bbf02c1eec0baeb9dd481bb0cfda0187d228fc30cef846d6e5dddf2138203bd25796b8de7ba', 'Admin', 'admin@yuraishabright.com', 'admin'),
(13, 'khamis03', 'scrypt:32768:8:1$zkXvrAHgS9q2OE3c$1ac8c034d7bfdadc84441d87c97c8a7db6f681ba7b98a2c13813a964de5786b8c5fdf6ac2e51aff7610551656013729c7a35271758f7eef59d62cf3bf315e38d', 'Khamis', 'khamis03@yuraishabright.com', 'manager'),
(15, 't1', 'scrypt:32768:8:1$ZPQ35WE6tWfj3AYa$66e966eb702345d7d8b10d9ccb79efba17e95250eae041ee8f03102f3387c050e545ddd59497be9cc2a54c11f5cf0ff228512647c521ca3e316fd85a45a19f9d', 'Test one', 't1@yuraishabright.com', 'manager');

--
-- Indexes for dumped tables
--

--
-- Indexes for table `tbl_client`
--
ALTER TABLE `tbl_client`
  ADD PRIMARY KEY (`client_id`),
  ADD UNIQUE KEY `client_name` (`client_name`),
  ADD KEY `reactivated_by` (`reactivated_by`);

--
-- Indexes for table `tbl_client_contact`
--
ALTER TABLE `tbl_client_contact`
  ADD PRIMARY KEY (`contact_id`),
  ADD KEY `client_id` (`client_id`);

--
-- Indexes for table `tbl_client_delay_log`
--
ALTER TABLE `tbl_client_delay_log`
  ADD PRIMARY KEY (`transaction_id`),
  ADD KEY `fk_delay_log_client` (`client_id`);

--
-- Indexes for table `tbl_client_transaction`
--
ALTER TABLE `tbl_client_transaction`
  ADD PRIMARY KEY (`transaction_id`),
  ADD KEY `user_id` (`user_id`);

--
-- Indexes for table `tbl_company_payment_info`
--
ALTER TABLE `tbl_company_payment_info`
  ADD PRIMARY KEY (`id`);

--
-- Indexes for table `tbl_delivery_log`
--
ALTER TABLE `tbl_delivery_log`
  ADD PRIMARY KEY (`delivery_id`),
  ADD KEY `supplier_id` (`supplier_id`),
  ADD KEY `material_id` (`material_id`),
  ADD KEY `user_id` (`user_id`);

--
-- Indexes for table `tbl_material`
--
ALTER TABLE `tbl_material`
  ADD PRIMARY KEY (`material_id`);

--
-- Indexes for table `tbl_payment_receipt`
--
ALTER TABLE `tbl_payment_receipt`
  ADD PRIMARY KEY (`receipt_id`);

--
-- Indexes for table `tbl_subsidy_tracker`
--
ALTER TABLE `tbl_subsidy_tracker`
  ADD PRIMARY KEY (`subsidy_id`),
  ADD UNIQUE KEY `uq_subsidy_year_month` (`subsidy_year`,`subsidy_month`),
  ADD KEY `updated_by` (`updated_by`);

--
-- Indexes for table `tbl_supplier`
--
ALTER TABLE `tbl_supplier`
  ADD PRIMARY KEY (`supplier_id`);

--
-- Indexes for table `tbl_user`
--
ALTER TABLE `tbl_user`
  ADD PRIMARY KEY (`user_id`),
  ADD UNIQUE KEY `username` (`username`);

--
-- AUTO_INCREMENT for dumped tables
--

--
-- AUTO_INCREMENT for table `tbl_client`
--
ALTER TABLE `tbl_client`
  MODIFY `client_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=12;

--
-- AUTO_INCREMENT for table `tbl_client_contact`
--
ALTER TABLE `tbl_client_contact`
  MODIFY `contact_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=37;

--
-- AUTO_INCREMENT for table `tbl_client_transaction`
--
ALTER TABLE `tbl_client_transaction`
  MODIFY `transaction_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=68;

--
-- AUTO_INCREMENT for table `tbl_delivery_log`
--
ALTER TABLE `tbl_delivery_log`
  MODIFY `delivery_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=46;

--
-- AUTO_INCREMENT for table `tbl_material`
--
ALTER TABLE `tbl_material`
  MODIFY `material_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=5;

--
-- AUTO_INCREMENT for table `tbl_payment_receipt`
--
ALTER TABLE `tbl_payment_receipt`
  MODIFY `receipt_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=4;

--
-- AUTO_INCREMENT for table `tbl_subsidy_tracker`
--
ALTER TABLE `tbl_subsidy_tracker`
  MODIFY `subsidy_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=42;

--
-- AUTO_INCREMENT for table `tbl_supplier`
--
ALTER TABLE `tbl_supplier`
  MODIFY `supplier_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=6;

--
-- AUTO_INCREMENT for table `tbl_user`
--
ALTER TABLE `tbl_user`
  MODIFY `user_id` int(11) NOT NULL AUTO_INCREMENT, AUTO_INCREMENT=16;

--
-- Constraints for dumped tables
--

--
-- Constraints for table `tbl_client`
--
ALTER TABLE `tbl_client`
  ADD CONSTRAINT `tbl_client_ibfk_1` FOREIGN KEY (`reactivated_by`) REFERENCES `tbl_user` (`user_id`) ON DELETE SET NULL;

--
-- Constraints for table `tbl_client_contact`
--
ALTER TABLE `tbl_client_contact`
  ADD CONSTRAINT `tbl_client_contact_ibfk_1` FOREIGN KEY (`client_id`) REFERENCES `tbl_client` (`client_id`) ON DELETE CASCADE;

--
-- Constraints for table `tbl_client_delay_log`
--
ALTER TABLE `tbl_client_delay_log`
  ADD CONSTRAINT `fk_delay_log_client` FOREIGN KEY (`client_id`) REFERENCES `tbl_client` (`client_id`) ON DELETE CASCADE;

--
-- Constraints for table `tbl_client_transaction`
--
ALTER TABLE `tbl_client_transaction`
  ADD CONSTRAINT `tbl_client_transaction_ibfk_1` FOREIGN KEY (`user_id`) REFERENCES `tbl_user` (`user_id`) ON DELETE SET NULL;

--
-- Constraints for table `tbl_delivery_log`
--
ALTER TABLE `tbl_delivery_log`
  ADD CONSTRAINT `tbl_delivery_log_ibfk_1` FOREIGN KEY (`supplier_id`) REFERENCES `tbl_supplier` (`supplier_id`) ON DELETE SET NULL,
  ADD CONSTRAINT `tbl_delivery_log_ibfk_2` FOREIGN KEY (`material_id`) REFERENCES `tbl_material` (`material_id`) ON DELETE CASCADE,
  ADD CONSTRAINT `tbl_delivery_log_ibfk_3` FOREIGN KEY (`user_id`) REFERENCES `tbl_user` (`user_id`) ON DELETE SET NULL;

--
-- Constraints for table `tbl_subsidy_tracker`
--
ALTER TABLE `tbl_subsidy_tracker`
  ADD CONSTRAINT `tbl_subsidy_tracker_ibfk_1` FOREIGN KEY (`updated_by`) REFERENCES `tbl_user` (`user_id`) ON DELETE SET NULL;
COMMIT;

/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
